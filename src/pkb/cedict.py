"""CC-CEDICT: pinyin and glosses for Chinese words, and splitting text into words.

CC-CEDICT (https://cc-cedict.org) is a free Chinese-English dictionary under
CC BY-SA 4.0. `pkb dict download` saves it once into the vault's `.pkb/` folder;
it is never part of the code repository. Everything here works without it, with
empty pinyin and glosses, splitting text by the learner's own collected items.
"""

from __future__ import annotations

from dataclasses import dataclass
import gzip
from pathlib import Path
import re
import shutil
from typing import Iterable, Optional
import urllib.request

CEDICT_URL = "https://www.mdbg.net/chinese/export/cedict/cedict_1_0_ts_utf-8_mdbg.txt.gz"
CEDICT_FILE = "cedict.txt.gz"
ATTRIBUTION = "CC-CEDICT (https://cc-cedict.org), CC BY-SA 4.0"
MAX_WORD_LEN = 8

_LINE_RE = re.compile(r"^(\S+) (\S+) \[([^\]]*)\] /(.*)/\s*$")
_CJK_RE = re.compile(r"[㐀-䶿一-鿿豈-﫿\U00020000-\U0002ffff]")


def is_cjk(ch: str) -> bool:
    return bool(_CJK_RE.fullmatch(ch))


def has_cjk(text: str) -> bool:
    return bool(_CJK_RE.search(text))


# -- pinyin ----------------------------------------------------------------------------

_MARKS = {
    "a": "āáǎàa", "e": "ēéěèe", "i": "īíǐìi", "o": "ōóǒòo", "u": "ūúǔùu", "ü": "ǖǘǚǜü",
}


def _syllable(syl: str) -> str:
    m = re.fullmatch(r"([a-zA-Zü:]+)([1-5])", syl)
    if not m:
        return syl.replace("u:", "ü").replace("U:", "Ü")
    letters, tone = m.group(1).replace("u:", "ü").replace("U:", "Ü"), int(m.group(2))
    lower = letters.lower()
    # Tone mark goes on a or e; on the o of "ou"; otherwise on the last vowel.
    if "a" in lower:
        idx = lower.index("a")
    elif "e" in lower:
        idx = lower.index("e")
    elif "ou" in lower:
        idx = lower.index("o")
    else:
        idx = max((i for i, c in enumerate(lower) if c in _MARKS), default=-1)
    if idx < 0:
        return letters
    marked = _MARKS[lower[idx]][tone - 1]
    if letters[idx].isupper():
        marked = marked.upper()
    return letters[:idx] + marked + letters[idx + 1:]


def pinyin_marks(numbered: str) -> str:
    """'bao1 zi5' -> 'bāozi'; 'nu:3' -> 'nǚ'. Syllables are joined like a dictionary would."""
    parts = [_syllable(s) for s in numbered.split()]
    return "".join(parts) if all(p.isalpha() for p in parts) else " ".join(parts)


_STRIP = str.maketrans({c: base for base, marks in _MARKS.items() for c in marks[:4]})


def plain_pinyin(text: str) -> str:
    """Pinyin without tones or spaces, for searching: 'bāo zi' -> 'baozi'."""
    return re.sub(r"[\s\d:]", "", text.lower().translate(_STRIP)).replace("ü", "v")


# -- dictionary -----------------------------------------------------------------------

@dataclass(frozen=True)
class Entry:
    traditional: str
    simplified: str
    pinyin_numbered: str
    definitions: tuple[str, ...]

    @property
    def pinyin(self) -> str:
        return pinyin_marks(self.pinyin_numbered)

    @property
    def is_idiom(self) -> bool:
        return any("(idiom" in d for d in self.definitions)

    def to_dict(self) -> dict[str, object]:
        return {"pinyin": self.pinyin, "traditional": self.traditional,
                "definitions": list(self.definitions)}


class Dictionary:
    """Entries by simplified and traditional form."""

    def __init__(self, entries: Iterable[Entry] = ()):
        self.by_word: dict[str, list[Entry]] = {}
        for e in entries:
            self.by_word.setdefault(e.simplified, []).append(e)
            if e.traditional != e.simplified:
                self.by_word.setdefault(e.traditional, []).append(e)

    def __bool__(self) -> bool:
        return bool(self.by_word)

    def __contains__(self, word: str) -> bool:
        return word in self.by_word

    def lookup(self, word: str) -> list[Entry]:
        return self.by_word.get(word, [])

    @classmethod
    def parse(cls, lines: Iterable[str]) -> "Dictionary":
        entries = []
        for line in lines:
            if line.startswith("#"):
                continue
            m = _LINE_RE.match(line)
            if m:
                trad, simp, pinyin, defs = m.groups()
                entries.append(Entry(trad, simp, pinyin, tuple(d for d in defs.split("/") if d)))
        return cls(entries)

    @classmethod
    def load(cls, path: Path) -> "Dictionary":
        if not path.exists():
            return cls()
        with open(path, "rb") as fh:
            gz = fh.read(2) == bytes([0x1F, 0x8B])  # gzip magic number, whatever the file is called
        opener = gzip.open if gz else open
        with opener(path, "rt", encoding="utf-8") as fh:
            return cls.parse(fh)


_cache: dict[Path, tuple[float, Dictionary]] = {}


def load_dictionary(internal_dir: Path) -> Dictionary:
    """The vault's dictionary (empty if not downloaded). Re-read only when the file changes."""
    path = Path(internal_dir) / CEDICT_FILE
    if not path.exists():
        return Dictionary()
    mtime = path.stat().st_mtime
    cached = _cache.get(path)
    if cached is None or cached[0] != mtime:
        cached = (mtime, Dictionary.load(path))
        _cache[path] = cached
    return cached[1]


def download(internal_dir: Path, url: str = CEDICT_URL, source_file: Optional[Path] = None) -> Path:
    """Save CC-CEDICT into the vault's internal folder; from a local file if given."""
    dest = Path(internal_dir) / CEDICT_FILE
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".part")
    if source_file is not None:
        src = Path(source_file)
        if src.suffix == ".gz":
            shutil.copyfile(src, tmp)
        else:
            with open(src, "rb") as fin, gzip.open(tmp, "wb") as fout:
                shutil.copyfileobj(fin, fout)
    else:
        req = urllib.request.Request(url, headers={"User-Agent": "pkb"})
        with urllib.request.urlopen(req, timeout=60) as resp, open(tmp, "wb") as fh:
            shutil.copyfileobj(resp, fh)
    if not Dictionary.load(tmp):
        tmp.unlink(missing_ok=True)
        raise ValueError("That file has no CC-CEDICT entries.")
    tmp.replace(dest)
    _cache.pop(dest, None)
    return dest


# -- splitting text into words ---------------------------------------------------------

def segment(text: str, dictionary: Dictionary, known: Iterable[str] = ()) -> list[str]:
    """Split text into words: longest match first against the dictionary and the
    learner's own items. Runs of non-Chinese text stay whole; unknown characters stand alone."""
    vocab = set(known)
    tokens: list[str] = []
    i, n = 0, len(text)
    while i < n:
        if not is_cjk(text[i]):
            j = i
            while j < n and not is_cjk(text[j]):
                j += 1
            tokens.append(text[i:j])
            i = j
            continue
        for length in range(min(MAX_WORD_LEN, n - i), 0, -1):
            piece = text[i:i + length]
            if length == 1 or piece in vocab or piece in dictionary:
                tokens.append(piece)
                i += length
                break
    return tokens
