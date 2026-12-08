"""Review cards built from the vault, for reviewing without an agent (phone, offline app).

Cards come from what the learner already has, so no AI is needed:

    explain        "Explain X in your own words"     -> your In my words + Mechanism
    prerequisites  "What does X build on?"           -> its requires links
    contrast       "X vs Y: what's the difference?"  -> both of your explanations
    past_probe     a question an agent asked before  -> your answer then, and its grade
    cloze/meaning/produce   Chinese, from your own sentences (see language_reviews)

`deck()` is today's set (due first, then new); `export()` is every card, for an app
that syncs. Self-grades are recorded like any review (FSRS schedule), but they never
change a concept's level: levels move only through probes an agent grades.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from pkb.concepts import Concept, ConceptGraph
from pkb.language import Collection
from pkb.language_reviews import LanguageReviewStore, build_language_session, make_probe
from pkb.language_reviews import record as record_language
from pkb.reviews import GRADES, ReviewStore, now_utc, probe_level_for

CONCEPT_CARD_MINUTES = 1.0
DECK_SIZE = 20


def _neighbours(graph: ConceptGraph, c: Concept) -> list[str]:
    names = []
    for rel in ("requires", "related", "contrasts", "area"):
        names += [graph.concepts[t].title for _, t in graph.targets(c, rel) if t]
    return list(dict.fromkeys(names))[:8]


def _explanation(c: Concept) -> str:
    parts = []
    if c.in_my_words.strip():
        parts.append(c.in_my_words.strip())
    if c.mechanism.strip():
        parts.append("Mechanism: " + c.mechanism.strip())
    return "\n\n".join(parts)


def concept_cards(graph: ConceptGraph, store: ReviewStore, c: Concept) -> list[dict[str, Any]]:
    base = {"kind": "concept", "key": c.id, "subject": c.title, "level": c.level_int,
            "neighbours": _neighbours(graph, c)}
    cards = []
    expl = _explanation(c)
    if expl:
        cards.append({**base, "id": f"c:{c.id}:explain", "type": "explain",
                      "front": f"Explain **{c.title}** in your own words. How does it work underneath?",
                      "back": expl})
    reqs = [graph.concepts[t].title for _, t in graph.targets(c, "requires") if t]
    if reqs:
        cards.append({**base, "id": f"c:{c.id}:prerequisites", "type": "prerequisites",
                      "front": f"What does **{c.title}** build on, and why does it need each?",
                      "back": "\n".join(f"- {r}" for r in reqs)})
    for _, t in graph.targets(c, "contrasts"):
        if t and _explanation(graph.concepts[t]) and expl:
            o = graph.concepts[t]
            cards.append({**base, "id": f"c:{c.id}:contrast:{o.id}", "type": "contrast",
                          "front": f"**{c.title}** vs **{o.title}**: what actually differs?",
                          "back": f"**{c.title}**: {expl}\n\n**{o.title}**: {_explanation(o)}"})
    for p in store.probes(c.id)[-3:]:
        if p.get("probe") and p.get("answer") and not p.get("self_graded"):
            cards.append({**base, "id": f"c:{c.id}:probe:{p['id']}", "type": "past_probe",
                          "front": p["probe"],
                          "back": f"Your answer then ({p.get('grade', '?')}): {p['answer']}"
                                  + (f"\n\nFeedback: {p['feedback']}" if p.get("feedback") else "")})
    return cards


def language_card(probe: dict[str, Any]) -> dict[str, Any]:
    back = [f"**{probe['answer']}**"]
    if probe.get("pinyin"):
        back.append(probe["pinyin"])
    if probe.get("gloss"):
        back.append("; ".join(probe["gloss"]))
    if probe.get("sentence"):
        s = probe["sentence"]
        back.append(f"「{s['text']}」 ({s['source']})" + (f"\n{s['translation']}" if s.get("translation") else ""))
    return {"kind": "language", "key": probe["item"], "subject": probe["item"], "type": probe["probe"],
            "id": f"l:{probe['item']}:{probe['probe']}", "front": probe["prompt"], "back": "\n\n".join(back),
            "status": probe.get("status"), "neighbours": [], "reason": probe.get("reason", "")}


def _rotate(cards: list[dict[str, Any]], n: int) -> Optional[dict[str, Any]]:
    return cards[n % len(cards)] if cards else None


def deck(vault: Path, now: Optional[datetime] = None, size: int = DECK_SIZE) -> dict[str, Any]:
    """Today's cards: concepts due (most forgotten first), then ones never reviewed, then Chinese."""
    now = now or now_utc()
    graph = ConceptGraph.load(vault)
    store = ReviewStore(vault)
    due, fresh = [], []
    for c in graph.concepts.values():
        if c.status == "parked":
            continue
        cards = concept_cards(graph, store, c)
        if not cards:
            continue
        stats = store.stats(c.id, now)
        n = len(store.probes(c.id))
        card = _rotate(cards, n)
        if stats is None:
            fresh.append((c.level_int, card))
        elif stats.due <= now:
            card["reason"] = "due"
            due.append((1 - stats.retention, card))
    out = [c for _, c in sorted(due, key=lambda x: -x[0])]
    out += [dict(c, reason="never reviewed") for _, c in sorted(fresh, key=lambda x: -x[0])]
    out = out[: max(0, size - min(size // 2, 10))] if out else []
    lang = build_language_session(vault, minutes=(size - len(out)) * 0.5, now=now)["queue"]
    out += [language_card(p) for p in lang]
    return {"generated": now.isoformat(), "cards": out[:size], "count": len(out[:size])}


def export(vault: Path, now: Optional[datetime] = None) -> dict[str, Any]:
    """Every card the vault can make, with each subject's schedule, for an offline app."""
    now = now or now_utc()
    graph = ConceptGraph.load(vault)
    store = ReviewStore(vault)
    cards = []
    for c in graph.concepts.values():
        stats = store.stats(c.id, now)
        for card in concept_cards(graph, store, c):
            card["due"] = stats.due.isoformat() if stats else None
            cards.append(card)
    col = Collection.load(vault)
    lstore = LanguageReviewStore(vault)
    for item in col.items.values():
        stats = lstore.stats(item.text, now)
        n = len(lstore.probes(item.text))
        for k in range(3):  # the probe types this item rotates through
            card = language_card(make_probe(item, col, n + k))
            card["due"] = stats.due.isoformat() if stats else None
            if card["id"] not in {x["id"] for x in cards}:
                cards.append(card)
    return {"generated": now.isoformat(), "vault": vault.name, "cards": cards, "count": len(cards),
            "grade_with": list(GRADES)}


def record_self_grade(vault: Path, kind: str, key: str, card_type: str, front: str, grade: str,
                      now: Optional[datetime] = None) -> dict[str, Any]:
    """Record a grade the learner gave themselves. Schedules the next review; no level change."""
    if grade not in GRADES:
        raise ValueError(f"grade must be one of {GRADES}")
    now = now or now_utc()
    if kind == "language":
        return record_language(vault, key, card_type, front, "(self-graded)", grade, now=now, self_graded=True)
    if kind != "concept":
        raise ValueError("kind must be 'concept' or 'language'")
    graph = ConceptGraph.load(vault)
    c = graph.get(key)
    store = ReviewStore(vault)
    event = store.append(c.id, {"ts": now.isoformat(), "kind": "probe", "level": probe_level_for(c),
                                "probe": front, "answer": "(self-graded)", "grade": grade,
                                "minutes": CONCEPT_CARD_MINUTES, "self_graded": True, "card": card_type})
    stats = store.stats(c.id, now)
    return {"id": event["id"], "next_due": stats.due.isoformat() if stats else None}
