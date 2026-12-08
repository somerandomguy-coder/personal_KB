"""The learner's own Chinese collection: words, characters, chengyu, and sentences.

Two folders:

    34-sentences/   one note per source (a reader chapter, a show, a chat), one sentence
                    per line: "- 我想买两个包子。 — I want two buns. ^s1"
    35-language/    one note per collected item: 包子.md (word), 饱.md (hanzi),
                    画蛇添足.md (chengyu)

Most links are found, not typed: a word contains its characters, and an item appears
in every collected sentence that contains it (substring match, reliable in Chinese for
words of two or more characters). Typed links (components, confusables) live in the
item's frontmatter. Tools write frontmatter, create stubs, and append captured
sentences verbatim; the learner's own notes (## My notes) are never touched.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
import re
from typing import Any, Iterable, Optional

from pkb.cedict import ATTRIBUTION, Dictionary, has_cjk, is_cjk, plain_pinyin, segment
from pkb.concepts import as_link, link_target, render_frontmatter, split_frontmatter, update_frontmatter

LANG_DIR = "35-language"
SENTENCES_DIR = "34-sentences"
DOMAIN = "languages"
KINDS = ("word", "hanzi", "chengyu")
STATUSES = ("new", "learning", "known")
# Typed links an item can have, all lists of [[item]] links.
RELATIONS = ("semantic_comp", "phonetic_comp", "confusable_with", "related")
MAX_GLOSSES = 4
MAX_SENTENCES = 30

_SENTENCE_RE = re.compile(r"^- (?P<text>.+?)(?: — (?P<translation>.+?))?(?: \^(?P<id>s\d+))?\s*$")
_BAD_NAME = re.compile(r'[\\/:*?"<>|#^\[\]]+')


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    return [str(v) for v in value] if isinstance(value, list) else [str(value)]


def _names(links: Any) -> list[str]:
    return [link_target(v) for v in _as_list(links) if link_target(v)]


# -- reading --------------------------------------------------------------------------

@dataclass
class Item:
    text: str
    kind: str
    path: str
    frontmatter: dict[str, Any]

    @property
    def status(self) -> str:
        return str(self.frontmatter.get("status") or "new")

    def links(self, relation: str) -> list[str]:
        return _names(self.frontmatter.get(relation))

    def summary(self) -> dict[str, Any]:
        fm = self.frontmatter
        out: dict[str, Any] = {"text": self.text, "kind": self.kind, "status": self.status,
                               "pinyin": fm.get("pinyin", ""), "gloss": _as_list(fm.get("gloss"))}
        if fm.get("traditional"):
            out["traditional"] = fm["traditional"]
        return out


@dataclass
class Sentence:
    text: str
    translation: str
    source: str
    path: str
    block: str

    def to_dict(self) -> dict[str, str]:
        out = {"text": self.text, "source": self.source, "link": f"[[{self.source}#^{self.block}]]"}
        if self.translation:
            out["translation"] = self.translation
        return out


@dataclass
class Collection:
    items: dict[str, Item] = field(default_factory=dict)
    sentences: list[Sentence] = field(default_factory=list)
    sources: dict[str, Path] = field(default_factory=dict)  # source title -> file

    @classmethod
    def load(cls, vault: Path) -> "Collection":
        col = cls()
        for path in sorted((vault / LANG_DIR).glob("*.md")):
            try:
                fm, _ = split_frontmatter(path.read_text(encoding="utf-8"))
            except ValueError:
                continue
            text = str(fm.get("text") or fm.get("title") or path.stem).strip()
            kind = str(fm.get("kind") or guess_kind(text, None))
            col.items[text] = Item(text, kind, path.relative_to(vault).as_posix(), fm)
        for path in sorted((vault / SENTENCES_DIR).glob("*.md")):
            try:
                fm, body = split_frontmatter(path.read_text(encoding="utf-8"))
            except ValueError:
                continue
            title = str(fm.get("title") or path.stem)
            col.sources[title] = path
            for line in body.splitlines():
                m = _SENTENCE_RE.match(line.strip())
                if m and has_cjk(m.group("text")):
                    col.sentences.append(Sentence(m.group("text").strip(), (m.group("translation") or "").strip(),
                                                  title, path.relative_to(vault).as_posix(), m.group("id") or ""))
        return col

    def containing(self, text: str) -> list[Item]:
        """Collected items that contain text (other than itself)."""
        return [i for t, i in self.items.items() if text in t and t != text]

    def sentences_with(self, text: str) -> list[Sentence]:
        return [s for s in self.sentences if text in s.text]


def guess_kind(text: str, dictionary: Optional[Dictionary]) -> str:
    if len(text) == 1:
        return "hanzi"
    if len(text) == 4 and dictionary is not None and any(e.is_idiom for e in dictionary.lookup(text)):
        return "chengyu"
    return "word"


# -- writing --------------------------------------------------------------------------

def safe_name(text: str) -> str:
    name = _BAD_NAME.sub(" ", text).strip().strip(".")
    return re.sub(r"\s+", " ", name) or "untitled"


def dictionary_fields(text: str, dictionary: Dictionary) -> dict[str, Any]:
    entries = dictionary.lookup(text)
    if not entries:
        return {}
    pinyins = list(dict.fromkeys(e.pinyin for e in entries))
    glosses = list(dict.fromkeys(d for e in entries for d in e.definitions))[:MAX_GLOSSES]
    out: dict[str, Any] = {"pinyin": " / ".join(pinyins), "gloss": glosses}
    trad = entries[0].traditional
    if trad != text:
        out["traditional"] = trad
    return out


def _parts_of(text: str, kind: str, collection: Collection) -> list[str]:
    """Collected items inside this one: characters of a word; words and characters of a chengyu."""
    if kind == "hanzi":
        return []
    return [t for t in collection.items if t != text and t in text and (kind == "chengyu" or len(t) == 1)]


def item_text(text: str, frontmatter: dict[str, Any]) -> str:
    title = frontmatter.get("text") or text
    lines = [render_frontmatter(frontmatter), f"# {title}", "", "## My notes",
             "<!-- Your own words: what it means to you, a mnemonic, how it's used, your own sentences. -->", ""]
    return "\n".join(lines)


def create_item(vault: Path, text: str, dictionary: Dictionary, kind: Optional[str] = None,
                source: Optional[str] = None) -> Item:
    """Create a stub for a collected item. Raises FileExistsError if it's collected already."""
    text = text.strip()
    if not text or not has_cjk(text):
        raise ValueError(f"'{text}' has no Chinese characters to collect.")
    kind = kind or guess_kind(text, dictionary)
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}")
    folder = vault / LANG_DIR
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{safe_name(text)}.md"
    if path.exists():
        raise FileExistsError(path.name)
    fm: dict[str, Any] = {"title": text, "domain": DOMAIN, "kind": kind, "text": text}
    fm.update(dictionary_fields(text, dictionary))
    fm.update({"status": "new", "added": date.today().isoformat()})
    if source:
        fm["sources"] = [as_link(source)]
    fm["tags"] = [f"kind/{kind}"]
    with open(path, "x", encoding="utf-8", newline="\n") as fh:
        fh.write(item_text(text, fm))
    return Item(text, kind, path.relative_to(vault).as_posix(), fm)


def refresh_parts(vault: Path, texts: Iterable[str]) -> list[str]:
    """Rewrite the `parts` links of the given items and of every item containing them."""
    col = Collection.load(vault)
    touched = set()
    for t in texts:
        touched.add(t)
        touched.update(i.text for i in col.containing(t))
    changed = []
    for t in sorted(touched):
        item = col.items.get(t)
        if item is None:
            continue
        parts = [as_link(p) for p in _parts_of(t, item.kind, col)]
        if parts != _as_list(item.frontmatter.get("parts")):
            update_frontmatter(vault / item.path, {"parts": parts or None})
            changed.append(t)
    return changed


def add_source(vault: Path, item: Item, source: str) -> bool:
    links = _as_list(item.frontmatter.get("sources"))
    if source in _names(links):
        return False
    update_frontmatter(vault / item.path, {"sources": links + [as_link(source)]})
    return True


def append_sentence(vault: Path, source: str, sentence: str, translation: str = "") -> tuple[str, str]:
    """Append a sentence to its source's note (created if new). Returns (path, block id)."""
    sentence = " ".join(sentence.split())
    if not sentence or not has_cjk(sentence):
        raise ValueError("A captured sentence needs Chinese text.")
    if " — " in sentence or re.search(r"\^s\d+\s*$", sentence):
        raise ValueError("Pass the translation separately, not inside the sentence.")
    folder = vault / SENTENCES_DIR
    folder.mkdir(parents=True, exist_ok=True)
    col = Collection.load(vault)
    path = col.sources.get(source) or folder / f"{safe_name(source)}.md"
    if not path.exists():
        fm = {"title": source, "domain": DOMAIN, "kind": "source", "tags": ["kind/source"]}
        path.write_text(render_frontmatter(fm) + f"# {source}\n\n", encoding="utf-8", newline="\n")
    raw = path.read_bytes().decode("utf-8")
    used = [int(n) for n in re.findall(r"\^s(\d+)\s*$", raw, re.MULTILINE)]
    block = f"s{max(used, default=0) + 1}"
    line = f"- {sentence}" + (f" — {' '.join(translation.split())}" if translation.strip() else "") + f" ^{block}"
    newline = "\r\n" if "\r\n" in raw else "\n"
    if raw and not raw.endswith(("\n", "\r\n")):
        raw += newline
    path.write_bytes((raw + line + newline).encode("utf-8"))
    return path.relative_to(vault).as_posix(), block


def set_relation(vault: Path, item: Item, relation: str, target: str, add: bool = True) -> bool:
    if relation not in RELATIONS:
        raise ValueError(f"relation must be one of {RELATIONS}")
    links = _as_list(item.frontmatter.get(relation))
    names = _names(links)
    if add == (target in names):
        return False
    new = links + [as_link(target)] if add else [v for v in links if link_target(v) != target]
    update_frontmatter(vault / item.path, {relation: new or None})
    return True


# -- reading for the learner ------------------------------------------------------------

def token_view(tokens: list[str], col: Collection, dictionary: Dictionary) -> list[dict[str, Any]]:
    out = []
    for tok in tokens:
        if not has_cjk(tok):
            continue
        entry: dict[str, Any] = {"text": tok, "collected": tok in col.items}
        if tok in col.items:
            entry["status"] = col.items[tok].status
        fields = dictionary_fields(tok, dictionary)
        if fields:
            entry["pinyin"], entry["gloss"] = fields["pinyin"], fields["gloss"][:2]
        out.append(entry)
    return out


def lookup(vault: Path, query: str, dictionary: Dictionary) -> dict[str, Any]:
    """Everything the learner's collection knows about query, in one answer."""
    query = query.strip()
    col = Collection.load(vault)
    if not has_cjk(query):
        return _lookup_latin(query, col)

    item = col.items.get(query)
    result: dict[str, Any] = {"query": query, "collected": item is not None}
    if item:
        result["item"] = item.summary()
        result["path"] = item.path
        result["sources"] = item.links("sources")
    entries = dictionary.lookup(query)
    if entries:
        result["dictionary"] = [e.to_dict() for e in entries]
        result["dictionary_source"] = ATTRIBUTION
    elif not dictionary:
        result["note"] = "No dictionary installed: run `pkb dict download` for pinyin and glosses."

    if len(query) > 1:
        result["characters"] = [
            {"text": ch, "collected": ch in col.items, **dictionary_fields(ch, dictionary)}
            for ch in dict.fromkeys(c for c in query if is_cjk(c))
        ]
    result["in_your_collection"] = [i.summary() for i in col.containing(query)]

    if item:
        for rel in RELATIONS:
            if item.links(rel):
                result[rel] = item.links(rel)
        comps = set(item.links("semantic_comp")) | set(item.links("phonetic_comp"))
        # Items that point at this one as a component (its family), and items sharing a component.
        family = [i.summary() for i in col.items.values() if i.text != query and (
            query in i.links("phonetic_comp") or query in i.links("semantic_comp")
            or comps & (set(i.links("semantic_comp")) | set(i.links("phonetic_comp"))))]
        if family:
            result["family"] = family
        pointing = [i.text for i in col.items.values() if query in i.links("confusable_with")]
        if pointing:
            result["confusable_with"] = sorted(set(result.get("confusable_with", [])) | set(pointing))

    sentences = col.sentences_with(query)
    result["sentences"] = [s.to_dict() for s in sentences[:MAX_SENTENCES]]
    if len(sentences) > MAX_SENTENCES:
        result["more_sentences"] = len(sentences) - MAX_SENTENCES
    return result


def _lookup_latin(query: str, col: Collection) -> dict[str, Any]:
    """Search the collection by pinyin (tones optional) or by English gloss."""
    q = query.lower()
    qp = plain_pinyin(query)
    hits = []
    for item in col.items.values():
        pin = str(item.frontmatter.get("pinyin", ""))
        glosses = " ".join(_as_list(item.frontmatter.get("gloss"))).lower()
        if (qp and qp in plain_pinyin(pin).replace("/", "")) or (len(q) > 2 and q in glosses):
            hits.append(item.summary())
    return {"query": query, "matches": hits}
