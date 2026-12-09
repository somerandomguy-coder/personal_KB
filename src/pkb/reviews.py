"""The review loop: probe records, FSRS scheduling, level rules and session building.

Review records are data that cannot be regenerated, so they live in the vault (under
git) as one JSON Lines file per concept: 50-reviews/<concept-id>.jsonl. Each line is
one event, appended and never rewritten:

- probe:    the learner answered a question aimed at one level of the concept
- implicit: credit given to a prerequisite when a harder probe that used it passed
- bridge:   the learner explained a shared mechanism between two concepts
- override: the learner changed the grade of an earlier probe

FSRS state is not stored: it is replayed from these events, so overrides, deleted
lines and new scheduler versions just work.
"""

from __future__ import annotations

import json
import math
import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Optional, Sequence

from fsrs import Card, Rating, Scheduler

from pkb.concepts import LEVELS, Concept, ConceptGraph
from pkb.models import LintIssue

REVIEWS_DIR = "50-reviews"

GRADES = ("again", "hard", "good", "easy")
PASSING = frozenset({"hard", "good", "easy"})
_RATINGS = {"again": Rating.Again, "hard": Rating.Hard, "good": Rating.Good, "easy": Rating.Easy}

# Rough minutes one probe takes, used for the daily budget.
PROBE_MINUTES = {1: 1.0, 2: 1.5, 3: 3.0, 4: 3.0, 5: 4.0}
BRIDGE_MINUTES = 3.0

PROBE_GUIDE = {
    2: "Free recall with nothing shown: what is it, and what are its key parts?",
    3: "Application: a small, typical task or scenario. How would they do it? A real use they describe also counts.",
    4: "Why and when not: the problem it solves, its trade-offs, when another option is better, or how it differs from what it's confused with.",
    5: "Deep: predict what happens in an unfamiliar case and explain the mechanism behind the prediction.",
}
BRIDGE_GUIDE = (
    "Ask how the two concepts share a mechanism: what maps onto what, and where the analogy "
    "breaks. Don't name the shared mechanism yourself."
)
HOW_TO_RUN = [
    "Ask one probe at a time, in your own words, aimed at the listed probe_level. Show nothing first: no note, no hints.",
    "Before grading, ask how sure they are (sure or unsure).",
    "Grade against the level guide and their note: again = wrong or blank, hard = right with big gaps or help, "
    "good = right, easy = right, fast and complete. Then show what was missing.",
    "Call pkb_record_review with their answer verbatim. The grade applies straight away; they can change it "
    "with pkb_override_review.",
    "If the answer shows their note is wrong or thin, ask them to fix it in their own words. Never edit it for them.",
]

# Below this retention a verified level is considered rusty enough that a failed probe lowers it.
DROP_RETENTION = 0.5
# Implicit credit only refreshes prerequisites that are (nearly) due, so it never inflates fresh cards.
IMPLICIT_CREDIT_BELOW = 0.9
# A concept is ready for a level-up probe when its retention is at least this.
LEVEL_UP_RETENTION = 0.85
BRIDGE_COOLDOWN_DAYS = 30
PARKED_WEIGHT = 0.3

SCHEDULER = Scheduler(learning_steps=(), relearning_steps=(), enable_fuzzing=False)

EmbedFn = Callable[[str], Sequence[float]]


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _parse_ts(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def is_parked(graph: ConceptGraph, concept_id: str) -> bool:
    """True if the concept, or any area it belongs to (transitively), is parked."""
    stack, seen = [concept_id], set()
    while stack:
        node = stack.pop()
        if node in seen:
            continue
        seen.add(node)
        c = graph.concepts[node]
        if c.status == "parked":
            return True
        stack.extend(t for _, t in graph.targets(c, "area") if t)
    return False


def importance(graph: ConceptGraph, concept_id: str) -> float:
    """Hubs matter more: concepts many others require, and areas with many parts."""
    score = 1 + 0.5 * len(graph.sources(concept_id, "requires")) + 0.25 * len(graph.sources(concept_id, "area"))
    return min(score, 3.0)


@dataclass
class CardStats:
    reviews: int
    lapses: int
    retention: float
    stability: float
    due: datetime
    last_reviewed: datetime
    last_grade: Optional[str]

    def as_dict(self) -> dict[str, Any]:
        return {
            "reviews": self.reviews,
            "lapses": self.lapses,
            "retention": round(self.retention, 3),
            "stability_days": round(self.stability, 1),
            "due": self.due.isoformat(timespec="minutes"),
            "last_reviewed": self.last_reviewed.isoformat(timespec="minutes"),
            "last_grade": self.last_grade,
        }


class ReviewStore:
    """Reads and appends review events for one vault."""

    def __init__(self, vault: Path):
        self.vault = vault
        self.folder = vault / REVIEWS_DIR
        self._cache: dict[str, list[dict[str, Any]]] = {}

    def path(self, concept_id: str) -> Path:
        return self.folder / f"{concept_id}.jsonl"

    def concept_ids(self) -> list[str]:
        if not self.folder.is_dir():
            return []
        # Files starting with "_" hold other records (e.g. _placement.jsonl), not a concept's reviews.
        return sorted(p.stem for p in self.folder.glob("*.jsonl") if not p.stem.startswith("_"))

    def events(self, concept_id: str) -> list[dict[str, Any]]:
        if concept_id not in self._cache:
            out: list[dict[str, Any]] = []
            path = self.path(concept_id)
            if path.exists():
                for line in path.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(event, dict) and "ts" in event and "kind" in event:
                        out.append(event)
            self._cache[concept_id] = out
        return self._cache[concept_id]

    def append(self, concept_id: str, event: dict[str, Any]) -> dict[str, Any]:
        event = {"id": uuid.uuid4().hex[:8], **event}
        self.folder.mkdir(parents=True, exist_ok=True)
        with open(self.path(concept_id), "a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")
        self._cache.pop(concept_id, None)
        return event

    # -- effective view ----------------------------------------------------------

    def effective_grade(self, concept_id: str, probe_id: str) -> Optional[str]:
        """The probe's grade after any overrides, or None if there is no such probe."""
        grade = None
        for e in self.events(concept_id):
            if e["kind"] == "probe" and e.get("id") == probe_id:
                grade = e.get("grade")
            elif e["kind"] == "override" and e.get("of") == probe_id and grade is not None:
                grade = e.get("grade")
        return grade

    def probes(self, concept_id: str) -> list[dict[str, Any]]:
        """Probe events with their latest outcome and any override applied."""
        probes: dict[str, dict[str, Any]] = {}
        order: list[str] = []
        for e in self.events(concept_id):
            if e["kind"] == "probe":
                probes[e["id"]] = dict(e)
                order.append(e["id"])
            elif e["kind"] in ("outcome", "override") and e.get("of") in probes:
                p = probes[e["of"]]
                p.update({k: e[k] for k in ("new_level", "new_source", "implicit", "inferred") if k in e})
                if e["kind"] == "override":
                    p["grade"] = e.get("grade")
                    p["overridden"] = {"id": e["id"], "ts": e["ts"], "reason": e.get("reason", "")}
        return [probes[i] for i in order]

    def has_implicit(self, concept_id: str, source_id: str) -> bool:
        return any(e["kind"] == "implicit" and e.get("source_id") == source_id for e in self.events(concept_id))

    def scheduling_events(self, concept_id: str) -> list[tuple[datetime, str]]:
        """(time, grade) pairs FSRS should see: probes, plus implicit credit whose source still passes."""
        out = [(_parse_ts(p["ts"]), p["grade"]) for p in self.probes(concept_id) if p.get("grade") in _RATINGS]
        for e in self.events(concept_id):
            if e["kind"] != "implicit":
                continue
            src = e.get("source_concept")
            if src and self.effective_grade(src, e.get("source_id", "")) in PASSING:
                out.append((_parse_ts(e["ts"]), "good"))
        return sorted(out, key=lambda x: x[0])

    def card(self, concept_id: str, until: Optional[datetime] = None) -> Optional[tuple[Card, int, str]]:
        """Replay FSRS. Returns (card, lapses, last grade) or None if never reviewed."""
        events = self.scheduling_events(concept_id)
        if until is not None:
            events = [e for e in events if e[0] <= until]
        if not events:
            return None
        card, lapses = Card(card_id=0), 0
        for ts, grade in events:
            if grade == "again" and card.stability is not None:
                lapses += 1
            card, _ = SCHEDULER.review_card(card, _RATINGS[grade], review_datetime=ts)
        return card, lapses, events[-1][1]

    def stats(self, concept_id: str, now: Optional[datetime] = None) -> Optional[CardStats]:
        now = now or now_utc()
        replay = self.card(concept_id)
        if replay is None:
            return None
        card, lapses, last_grade = replay
        assert card.due is not None and card.last_review is not None and card.stability is not None
        return CardStats(
            reviews=len(self.scheduling_events(concept_id)),
            lapses=lapses,
            retention=SCHEDULER.get_card_retrievability(card, current_datetime=max(now, card.last_review)),
            stability=card.stability,
            due=card.due,
            last_reviewed=card.last_review,
            last_grade=last_grade,
        )

    def retention(self, concept_id: str, now: Optional[datetime] = None) -> Optional[float]:
        s = self.stats(concept_id, now)
        return None if s is None else s.retention

    def minutes_on(self, day: date) -> float:
        """Minutes of probes and bridges recorded on a local calendar day."""
        total = 0.0
        for cid in self.concept_ids():
            for e in self.events(cid):
                if e["kind"] in ("probe", "bridge") and _parse_ts(e["ts"]).astimezone().date() == day:
                    total += float(e.get("minutes") or 0)
        return total

    def last_bridge(self, a: str, b: str) -> Optional[datetime]:
        latest = None
        for cid, other in ((a, b), (b, a)):
            for e in self.events(cid):
                if e["kind"] == "bridge" and e.get("with") == other:
                    ts = _parse_ts(e["ts"])
                    latest = ts if latest is None or ts > latest else latest
        return latest

    def lint(self, graph: ConceptGraph) -> list[LintIssue]:
        issues = []
        for cid in self.concept_ids():
            if cid not in graph.concepts:
                issues.append(LintIssue(
                    severity="warning",
                    message=f"Review history for '{cid}' has no matching concept in 30-concepts/ "
                            "(renamed? rename the .jsonl file to match)",
                    document_id=f"{REVIEWS_DIR}/{cid}.jsonl",
                ))
        return issues


# ------------------------------------------------------------------------------
# Level rules
# ------------------------------------------------------------------------------

def level_outcome(
    current: int, source: str, probe_level: int, grade: str, retention_before: Optional[float],
    fresh: bool = False,
) -> tuple[int, str, str]:
    """New (level, source) after a probe, and a short explanation.

    - Fresh (met today, or never met and not known from before): recalling it right
      after learning shows level 1, "met". Level 2 needs recall on a later day.
    - Fail on a concept at level 0: it is now met (the correction introduces it).
    - Pass above the current level: level up to the probed level, verified.
    - Pass at the current level: the level is now verified.
    - Fail at or below the current level: an unverified level (claimed or inferred)
      drops below the failed level; a verified level drops one step only if it was
      rusty (retention under 50%), otherwise one miss is tolerated and FSRS brings
      the concept back soon.
    - Fail above the current level: nothing changes. It was a stretch.
    """
    if fresh and current <= 1 and probe_level >= 2:
        if grade in PASSING:
            return 1, "verified", ("met: recalled right after learning. Recall it again on "
                                   "another day for level 2")
        return 1, "inferred", "met: missed it, and the correction is the introduction"
    if grade in PASSING:
        if probe_level > current:
            return probe_level, "verified", f"level up: passed a level-{probe_level} probe"
        if probe_level == current:
            return current, "verified", "level confirmed"
        return current, source, "passed a probe below the current level"
    if probe_level > current:
        if current == 0:
            return 1, "inferred", "met: missed it, and the correction is the introduction"
        return current, source, "not there yet: failed a probe above the current level"
    if source != "verified":
        new = min(current, probe_level - 1)
        return new, "inferred", f"{source} level not confirmed: failed a level-{probe_level} probe"
    if retention_before is None or retention_before < DROP_RETENTION:
        return current - 1, "inferred", "level lowered one step: failed a probe on a rusty concept"
    return current, source, "one miss on a well-kept level: kept, and it will come back for review soon"


def probe_level_for(concept: Concept) -> int:
    return min(max(concept.level_int, 2), 5)


# ------------------------------------------------------------------------------
# Session building
# ------------------------------------------------------------------------------

_STOPWORDS = frozenset(
    "a an and are as at be by for from has have in is it its of on or that the this to was were with "
    "which who what when where how why not no but so than then them they their there these those you your "
    "can will just into out up down over under one two".split()
)


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"\w+", text.lower()) if w not in _STOPWORDS and len(w) > 2}


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def _linked(graph: ConceptGraph, a: str, b: str) -> bool:
    ca, cb = graph.concepts[a], graph.concepts[b]
    return any(t == b for rel in ca.links for _, t in graph.targets(ca, rel)) or any(
        t == a for rel in cb.links for _, t in graph.targets(cb, rel)
    )


def _areas(graph: ConceptGraph, concept_id: str) -> set[str]:
    return {t for _, t in graph.targets(graph.concepts[concept_id], "area") if t}


def find_bridge(
    graph: ConceptGraph,
    store: ReviewStore,
    now: datetime,
    prefer: Iterable[str] = (),
    embed: Optional[EmbedFn] = None,
) -> Optional[dict[str, Any]]:
    """Pick two concepts whose Mechanism lines are similar but that sit in different
    domains or areas and are not linked yet: a candidate analogy for the learner."""
    pool = [
        c for c in graph.concepts.values()
        if c.mechanism and c.level_int >= 2 and not is_parked(graph, c.id)
    ]
    if len(pool) < 2:
        return None
    if embed is not None:
        vectors = {c.id: list(embed(c.mechanism)) for c in pool}
        similarity = lambda a, b: _cosine(vectors[a], vectors[b])  # noqa: E731
    else:
        words = {c.id: _words(c.mechanism) for c in pool}

        def similarity(a: str, b: str) -> float:
            union = words[a] | words[b]
            return len(words[a] & words[b]) / len(union) if union else 0.0

    preferred = set(prefer)
    best: Optional[tuple[float, str, str]] = None
    for i, a in enumerate(pool):
        for b in pool[i + 1:]:
            if a.domain == b.domain and _areas(graph, a.id) & _areas(graph, b.id):
                continue  # same neighbourhood: not a bridge
            if _linked(graph, a.id, b.id):
                continue
            last = store.last_bridge(a.id, b.id)
            if last is not None and (now - last).days < BRIDGE_COOLDOWN_DAYS:
                continue
            score = similarity(a.id, b.id)
            if a.id in preferred or b.id in preferred:
                score += 0.05
            if best is None or score > best[0]:
                best = (score, a.id, b.id)
    if best is None:
        return None
    score, a_id, b_id = best
    a, b = graph.concepts[a_id], graph.concepts[b_id]
    return {
        "kind": "bridge",
        "concepts": [a.title, b.title],
        "concept_ids": [a.id, b.id],
        "mechanisms": {a.title: a.mechanism, b.title: b.mechanism},
        "similarity": round(score, 3),
        "probe_guide": BRIDGE_GUIDE,
        "est_minutes": BRIDGE_MINUTES,
        "reason": "similar mechanisms in different parts of the map, not linked yet",
    }


def _item(graph: ConceptGraph, c: Concept, kind: str, probe_level: int, reason: str,
          stats: Optional[CardStats], priority: float) -> dict[str, Any]:
    return {
        "kind": kind,
        "concept": c.title,
        "concept_id": c.id,
        "domain": c.domain,
        "level": c.level_int,
        "level_name": LEVELS[c.level_int],
        "level_source": c.level_source,
        "probe_level": probe_level,
        "probe_guide": PROBE_GUIDE[probe_level],
        "est_minutes": PROBE_MINUTES[probe_level],
        "retention": None if stats is None else round(stats.retention, 3),
        "reason": reason,
        "in_my_words": c.in_my_words,
        "mechanism": c.mechanism,
        "_priority": priority,
        "_group": sorted(_areas(graph, c.id))[0] if _areas(graph, c.id) else c.domain,
    }


def _interleave(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep priority order, but avoid two items from the same area in a row when possible."""
    remaining, out = list(items), []
    while remaining:
        pick = 0
        if out:
            for i, it in enumerate(remaining):
                if it["_group"] != out[-1]["_group"]:
                    pick = i
                    break
        out.append(remaining.pop(pick))
    return out


def build_session(
    graph: ConceptGraph,
    store: ReviewStore,
    minutes: float,
    now: Optional[datetime] = None,
    embed: Optional[EmbedFn] = None,
) -> dict[str, Any]:
    now = now or now_utc()
    due: list[dict[str, Any]] = []
    unverified: list[dict[str, Any]] = []
    ready: list[dict[str, Any]] = []

    for c in graph.concepts.values():
        if c.level_int < 1:
            continue
        parked = is_parked(graph, c.id)
        weight = importance(graph, c.id) * (PARKED_WEIGHT if parked else 1.0)
        stats = store.stats(c.id, now)
        if stats is not None and stats.due <= now:
            due.append(_item(graph, c, "review", probe_level_for(c), "due for review",
                             stats, (1 - stats.retention) * weight))
        elif stats is None and c.level_int == 1 and not parked and not c.met_today:
            met = c.frontmatter.get("met_on")
            unverified.append(_item(
                graph, c, "first_recall", 2,
                f"met{' on ' + str(met) if met else ''}, never recalled since: first recall for level 2",
                None, 0.6 * weight,
            ))
        elif stats is None and c.level_int >= 2 and not parked:
            unverified.append(_item(
                graph, c, "verify", probe_level_for(c),
                f"level {c.level_int} is {c.level_source}, never checked",
                None, 0.5 * weight * (1.0 if c.level_source == "claimed" else 0.8),
            ))
        elif (
            stats is not None and not parked and c.level_int < 5 and not c.met_today
            and stats.retention >= LEVEL_UP_RETENTION and stats.last_grade in PASSING
            and all(
                t is not None and graph.concepts[t].level_int >= 2
                for _, t in graph.targets(c, "requires")
            )
        ):
            ready.append(_item(graph, c, "level_up", c.level_int + 1 if c.level_int >= 2 else 2,
                               f"well kept at level {c.level_int}; try the next level",
                               stats, weight))

    # Prerequisites of concepts failed in the last week get checked sooner.
    recent_fail = set()
    for cid in store.concept_ids():
        if cid not in graph.concepts:
            continue
        for p in store.probes(cid)[-1:]:
            if p.get("grade") == "again" and (now - _parse_ts(p["ts"])).days < 7:
                recent_fail.update(t for _, t in graph.targets(graph.concepts[cid], "requires") if t)
    for item in due + unverified:
        if item["concept_id"] in recent_fail:
            item["_priority"] *= 2
            item["reason"] += "; a concept that builds on it was just missed"

    candidates = sorted(due + unverified, key=lambda it: -it["_priority"])
    level_up = max(ready, key=lambda it: it["_priority"], default=None)
    bridge = find_bridge(graph, store, now, prefer=[it["concept_id"] for it in candidates[:10]], embed=embed)

    reserve = sum(x["est_minutes"] for x in (level_up, bridge) if x is not None)
    if candidates and minutes < reserve + PROBE_MINUTES[2]:
        # A short session goes to what is due; level-ups and bridges wait.
        reserve, level_up, bridge = 0.0, None, None
    budget = minutes - reserve
    chosen, used = [], 0.0
    for it in candidates:
        if used + it["est_minutes"] <= budget:
            chosen.append(it)
            used += it["est_minutes"]
    queue = _interleave(chosen)
    if level_up is not None and used + level_up["est_minutes"] <= minutes:
        queue.append(level_up)
        used += level_up["est_minutes"]
    if bridge is not None and used + bridge["est_minutes"] <= minutes:
        queue.append(bridge)
        used += bridge["est_minutes"]

    for it in queue:
        it.pop("_priority", None)
        it.pop("_group", None)
    return {
        "queue": queue,
        "est_minutes": round(used, 1),
        "due_total": len(due),
        "due_left_for_later": len([d for d in due if d not in queue]),
        "unverified_total": len(unverified),
        "how_to_run": HOW_TO_RUN,
    }
