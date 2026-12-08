"""Reviewing the Chinese collection: probes built from the learner's own sentences.

Each collected item has its own history in 50-reviews/zh/<item>.jsonl, scheduled with
the same FSRS replay as concepts. Probe types:

    cloze     one of your sentences with the item blanked: recall it (meaning as a hint)
    meaning   the item in one of your sentences: give its pinyin and meaning
    produce   the meaning (and pinyin): write or say the item

New items enter theme-first: from one source at a time, a few per day, never a
same-category batch. Status follows the schedule: new -> learning on the first
pass, learning -> known once FSRS stability reaches KNOWN_STABILITY_DAYS, and a
miss on a known item sends it back to learning.
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional

from pkb.language import Collection, Item, Sentence, _as_list, _names, safe_name
from pkb.reviews import GRADES, PASSING, REVIEWS_DIR, ReviewStore, _parse_ts, now_utc

LANG_REVIEWS_DIR = f"{REVIEWS_DIR}/zh"
PROBE_TYPES = ("cloze", "meaning", "produce")
LANG_PROBE_MINUTES = 0.5
NEW_PER_DAY = 5
KNOWN_STABILITY_DAYS = 21.0
LANGUAGE_SHARE = 0.4  # of a session, when both concepts and language items are waiting
BLANK = "＿"

LANG_HOW_TO_RUN = [
    "Language items: show only `prompt`, never `answer`, until the learner has answered.",
    "Grade: again (wrong or blank), hard (right after a long pause or with the hint), good, easy.",
    "Record with pkb_record_language_review, the learner's answer verbatim.",
    "If the answer was another collected item, the result says so: if they keep mixing the two, "
    "offer a confusable_with link (pkb_language_link) and a short contrast note in their own words.",
]


class LanguageReviewStore(ReviewStore):
    """Review events per collected item, in 50-reviews/zh/."""

    def __init__(self, vault: Path):
        super().__init__(vault)
        self.folder = vault / LANG_REVIEWS_DIR

    def path(self, item: str) -> Path:
        return self.folder / f"{safe_name(item)}.jsonl"

    def item_ids(self) -> list[str]:
        return self.concept_ids()

    def reviews_today(self, day: date) -> list[str]:
        """Items whose first probe was on this local day (new items introduced today)."""
        out = []
        for name in self.item_ids():
            probes = [e for e in self.events(name) if e["kind"] == "probe"]
            if probes and _parse_ts(probes[0]["ts"]).astimezone().date() == day:
                out.append(name)
        return out


# -- building probes -------------------------------------------------------------------

def _hint(item: Item) -> str:
    glosses = _as_list(item.frontmatter.get("gloss"))
    return glosses[0] if glosses else ""


def _pick_sentence(sentences: list[Sentence], n: int) -> Optional[Sentence]:
    return sentences[n % len(sentences)] if sentences else None


def make_probe(item: Item, col: Collection, n_reviews: int) -> dict[str, Any]:
    """A probe for the item, rotating sentences and types as reviews accumulate."""
    sentences = col.sentences_with(item.text)
    sentence = _pick_sentence(sentences, n_reviews)
    pinyin = str(item.frontmatter.get("pinyin", ""))
    hint = _hint(item)
    if item.kind == "hanzi":
        words = [i.text for i in col.containing(item.text)]
        probe = "meaning"
        context = sentence.text if sentence else (words[n_reviews % len(words)] if words else item.text)
        prompt = f"What is the pinyin and meaning of 「{item.text}」 in: {context}"
        answer = f"{item.text} {pinyin}: {hint}".strip()
    elif sentence is not None and n_reviews % 3 != 2:
        probe = "cloze"
        blanked = sentence.text.replace(item.text, BLANK * len(item.text))
        prompt = f"Fill the gap: {blanked}" + (f"  (hint: {hint})" if hint else "")
        answer = item.text
    elif n_reviews % 2 == 0 or not hint:  # 'produce' needs a meaning to start from
        probe = "meaning"
        context = f" in: {sentence.text}" if sentence else ""
        prompt = f"What does 「{item.text}」 mean, and how is it read{context}?"
        answer = f"{pinyin}: {hint}".strip(": ")
    else:
        probe = "produce"
        prompt = f"Write or say the {item.kind} for: {hint}" + (f" ({pinyin})" if pinyin else "")
        answer = item.text
    out: dict[str, Any] = {
        "kind": "language", "item": item.text, "item_kind": item.kind, "probe": probe,
        "prompt": prompt, "answer": answer, "pinyin": pinyin, "gloss": _as_list(item.frontmatter.get("gloss")),
        "status": item.status, "est_minutes": LANG_PROBE_MINUTES,
    }
    if sentence is not None:
        out["sentence"] = sentence.to_dict()
    return out


def build_language_session(vault: Path, minutes: float, now: Optional[datetime] = None,
                           store: Optional[LanguageReviewStore] = None) -> dict[str, Any]:
    """Due items (most forgotten first), then a few new items from one source."""
    now = now or now_utc()
    store = store or LanguageReviewStore(vault)
    col = Collection.load(vault)
    due, new = [], []
    for item in col.items.values():
        stats = store.stats(item.text, now)
        if stats is None:
            if item.status == "new":
                new.append(item)
        elif stats.due <= now:
            due.append((1 - stats.retention, item, len(store.probes(item.text))))
    due.sort(key=lambda x: -x[0])

    # New items: theme-first, from the source with the oldest captured new items.
    allowance = max(0, NEW_PER_DAY - len(store.reviews_today(now.astimezone().date())))
    by_source: dict[str, list[Item]] = {}
    for item in new:
        src = (_names(item.frontmatter.get("sources")) or ["(no source)"])[0]
        by_source.setdefault(src, []).append(item)
    new_pick: list[Item] = []
    for src in sorted(by_source, key=lambda s: min(str(i.frontmatter.get("added", "")) for i in by_source[s])):
        if len(new_pick) >= allowance:
            break
        new_pick.extend(by_source[src][: allowance - len(new_pick)])

    queue, used = [], 0.0
    for _, item, n in due:
        if used + LANG_PROBE_MINUTES > minutes:
            break
        probe = make_probe(item, col, n)
        probe["reason"] = "due for review"
        queue.append(probe)
        used += LANG_PROBE_MINUTES
    for item in new_pick:
        if used + LANG_PROBE_MINUTES > minutes:
            break
        probe = make_probe(item, col, 0)
        probe["reason"] = "new, from " + ((_names(item.frontmatter.get("sources")) or ["your collection"])[0])
        queue.append(probe)
        used += LANG_PROBE_MINUTES
    return {"queue": queue, "est_minutes": round(used, 1), "due_total": len(due),
            "new_waiting": len(new), "how_to_run": LANG_HOW_TO_RUN}


def waiting_count(vault: Path, now: Optional[datetime] = None) -> int:
    """How many language items are due or new (to share a session's budget)."""
    s = build_language_session(vault, minutes=1e9, now=now)
    return len(s["queue"])


# -- recording ---------------------------------------------------------------------------

def record(vault: Path, item_text: str, probe: str, prompt: str, answer: str, grade: str,
           minutes: float = LANG_PROBE_MINUTES, store: Optional[LanguageReviewStore] = None,
           now: Optional[datetime] = None, self_graded: bool = False) -> dict[str, Any]:
    """Append a probe and move the item's status. Returns what changed."""
    from pkb.concepts import update_frontmatter

    if grade not in GRADES:
        raise ValueError(f"grade must be one of {GRADES}")
    if probe not in PROBE_TYPES:
        raise ValueError(f"probe must be one of {PROBE_TYPES}")
    col = Collection.load(vault)
    item = col.items.get(item_text)
    if item is None:
        raise LookupError(f"'{item_text}' isn't collected.")
    store = store or LanguageReviewStore(vault)
    now = now or now_utc()
    event: dict[str, Any] = {"ts": now.isoformat(), "kind": "probe", "probe": probe, "prompt": prompt,
                             "answer": answer, "grade": grade, "minutes": minutes}
    # An answer that is another collected item is a confusion worth knowing about.
    confused = sorted(t for t in col.items if t != item_text and t == answer.strip())
    if confused:
        event["confused_with"] = confused[0]
    if self_graded:
        event["self_graded"] = True
    event = store.append(item_text, event)

    stats = store.stats(item_text, now)
    old = item.status
    status = old
    if grade in PASSING and old == "new":
        status = "learning"
    if stats is not None and stats.stability >= KNOWN_STABILITY_DAYS and grade in PASSING:
        status = "known"
    if grade == "again" and old == "known":
        status = "learning"
    if status != old:
        update_frontmatter(vault / item.path, {"status": status})
    out: dict[str, Any] = {"id": event["id"], "status": status, "previous_status": old,
                           "next_due": stats.due.isoformat() if stats else None}
    if confused:
        times = sum(1 for e in store.events(item_text) if e.get("confused_with") == confused[0])
        out["confused_with"] = {"item": confused[0], "times": times,
                                "suggest_link": times >= 2 and confused[0] not in item.links("confusable_with")}
    return out


def confusions(vault: Path, store: Optional[LanguageReviewStore] = None) -> list[tuple[str, str, int]]:
    """(item, answered-instead, times) for every recorded confusion."""
    store = store or LanguageReviewStore(vault)
    counts: dict[tuple[str, str], int] = {}
    for name in store.item_ids():
        for e in store.events(name):
            other = e.get("confused_with")
            if e["kind"] == "probe" and other:
                fm_item = name
                key = (fm_item, other)
                counts[key] = counts.get(key, 0) + 1
    return [(a, b, n) for (a, b), n in sorted(counts.items())]
