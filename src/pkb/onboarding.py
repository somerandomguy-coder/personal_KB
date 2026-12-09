"""Onboarding and gap finding over the concept map.

Based on Knowledge Space Theory (Doignon & Falmagne), the theory behind ALEKS:
what a learner knows is closed under prerequisites. If they can use Kubernetes,
they know Docker; if they don't know Docker, they can't use Kubernetes. So one
answer settles many concepts, and placement asks about hubs first.

- placement: which concept to ask about next, and what an answer implies
- calibration: how well the learner's claims match their probe results
- frontier: concepts whose prerequisites are known (ready to learn), ranked
- gaps: prerequisite, sibling and big-picture gaps in what is known
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from pkb.concepts import LEVELS, Concept, ConceptGraph
from pkb.reviews import PASSING, PROBE_GUIDE, REVIEWS_DIR, ReviewStore, is_parked, now_utc

PLACEMENT_FILE = "_placement.jsonl"
MAX_PLACEMENT_QUESTIONS = 25

LEVEL_CHOICES = {
    0: "never heard of it",
    1: "heard of it",
    2: "could say what it is",
    3: "can use it",
    4: "know why and when not to use it",
    5: "could explain how it works inside and teach it",
}


def is_assessed(c: Concept) -> bool:
    """A level was ever set for this concept (by a claim, an inference, or a probe)."""
    return c.level_int > 0 or "level_updated" in c.frontmatter


def is_goal(c: Concept) -> bool:
    return c.frontmatter.get("goal") is True


def scope(graph: ConceptGraph, area: Optional[str]) -> set[str]:
    """An area, everything under it, and everything those concepts require. Parked excluded."""
    if area is None:
        ids = set(graph.concepts)
    else:
        root = graph.get(area)
        ids = {root.id} | graph.descendants(root.id)
        for cid in list(ids):
            ids |= graph.prerequisites(cid)
    return {i for i in ids if not is_parked(graph, i)}


# ------------------------------------------------------------------------------
# Calibration
# ------------------------------------------------------------------------------

def calibration(store: ReviewStore) -> dict[str, Any]:
    """Compare claimed levels with probe results.

    A probe at or below a claimed level that passes is accurate; one that fails is an
    overclaim. A probe above the claim that passes is an underclaim.
    """
    accurate = over = under = 0
    for cid in store.concept_ids():
        for p in store.probes(cid):
            if p.get("prior_source") != "claimed" or p.get("prior_level") is None:
                continue
            if p["prior_level"] == 0 and not p.get("prior_assessed"):
                continue  # an untouched stub, recorded before "unassessed" existed
            claimed, probed, passed = p["prior_level"], p.get("level", 0), p.get("grade") in PASSING
            if probed <= claimed:
                if passed:
                    accurate += 1
                else:
                    over += 1
            elif passed:
                under += 1
    samples = accurate + over
    accuracy = accurate / samples if samples else None
    if samples < 3:
        verdict, check_every = "not enough data yet", 2
    elif accuracy is not None and accuracy >= 0.8:
        verdict, check_every = "well calibrated: fewer checks", 4
    elif accuracy is not None and accuracy < 0.6:
        verdict, check_every = "tends to overclaim: check every claim", 1
    else:
        verdict, check_every = "fairly calibrated", 2
    return {
        "checked_claims": samples, "accurate": accurate, "overclaimed": over, "underclaimed": under,
        "accuracy": None if accuracy is None else round(accuracy, 2),
        "verdict": verdict, "check_every": check_every,
    }


# ------------------------------------------------------------------------------
# Placement
# ------------------------------------------------------------------------------

class PlacementLog:
    """Claims made during placement, in 50-reviews/_placement.jsonl."""

    def __init__(self, vault: Path):
        self.path = vault / REVIEWS_DIR / PLACEMENT_FILE

    def events(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(event, dict):
                out.append(event)
        return out

    def append(self, event: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")

    def claims_since_check(self) -> int:
        n = 0
        for e in reversed(self.events()):
            if e.get("verify"):
                break
            if e.get("level", 0) >= 2:
                n += 1
        return n

    def questions_in(self, area_id: Optional[str]) -> int:
        return sum(1 for e in self.events() if e.get("area") == area_id)


def placement_candidates(graph: ConceptGraph, ids: set[str]) -> list[dict[str, Any]]:
    """Unassessed concepts ranked by how much one answer about them would settle.

    Knowing X settles its unassessed prerequisites; not knowing X settles its unassessed
    dependents. With no other evidence both answers are equally likely, so the expected
    number of concepts settled is the average of the two. Areas get a bonus for their
    parts: the big picture first, then the pieces.
    """
    open_ids = {i for i in ids if not is_assessed(graph.concepts[i])}
    ranked = []
    for cid in open_ids:
        below = len(graph.prerequisites(cid) & open_ids)
        above = len(graph.dependents(cid) & open_ids)
        parts = len(graph.descendants(cid) & open_ids)
        score = 0.5 * below + 0.5 * above + 0.5 * parts
        ranked.append({"id": cid, "score": score, "settles_if_known": below,
                       "settles_if_unknown": above + parts})
    ranked.sort(key=lambda r: (-r["score"], graph.concepts[r["id"]].title.lower()))
    return ranked


def implied_by_claim(graph: ConceptGraph, concept_id: str, level: int, ids: set[str]) -> dict[int, set[str]]:
    """Unassessed concepts whose level a claim implies, by implied level.

    - Level 3+ (can use it): its prerequisites are known well enough to recall: level 2.
    - Level 0-1 (doesn't know it): what requires it can't be known yet: level 0.
      Never heard of an area: its parts are unknown too.
    """
    open_ids = {i for i in ids if not is_assessed(graph.concepts[i])}
    implied: dict[int, set[str]] = {}
    if level >= 3:
        implied[2] = graph.prerequisites(concept_id) & open_ids
    elif level <= 1:
        below = graph.dependents(concept_id)
        if level == 0:
            below |= graph.descendants(concept_id)
        implied[0] = below & open_ids
    return {k: v for k, v in implied.items() if v}


# ------------------------------------------------------------------------------
# Frontier and gaps
# ------------------------------------------------------------------------------

def _goal_related(graph: ConceptGraph) -> set[str]:
    related: set[str] = set()
    for c in graph.concepts.values():
        if is_goal(c):
            related |= {c.id} | graph.prerequisites(c.id) | graph.descendants(c.id)
            for d in graph.descendants(c.id):
                related |= graph.prerequisites(d)
    return related


def frontier(graph: ConceptGraph, area: Optional[str] = None, limit: int = 10) -> list[dict[str, Any]]:
    """Concepts the learner doesn't know yet (level 0-1) whose prerequisites they know
    (level 2+): what they are ready to learn. Ranked by goals, what it unlocks, and how
    much of its area they already know."""
    ids = scope(graph, area)
    goal_related = _goal_related(graph)
    out = []
    for cid in ids:
        c = graph.concepts[cid]
        if c.level_int >= 2:
            continue
        prereqs = graph.targets(c, "requires")
        if any(t is None or graph.concepts[t].level_int < 2 for _, t in prereqs):
            continue
        unlocks = len(graph.sources(cid, "requires"))
        areas = [t for _, t in graph.targets(c, "area") if t]
        siblings = {s for a in areas for s in graph.sources(a, "area")} - {cid}
        known_siblings = sum(1 for s in siblings if graph.concepts[s].level_int >= 2)
        interest = known_siblings / len(siblings) if siblings else 0.0
        score = 1 + 0.5 * unlocks + interest + (2 if cid in goal_related else 0) + (0.25 if c.level_int == 1 else 0)
        reasons = []
        if cid in goal_related:
            reasons.append("on the way to a goal")
        if unlocks:
            reasons.append(f"unlocks {unlocks} concept{'s' if unlocks > 1 else ''}")
        if known_siblings:
            reasons.append(f"you know {known_siblings} of its {len(siblings)} neighbours")
        if prereqs:
            reasons.append("prerequisites known")
        out.append({**c.summary(), "score": round(score, 2), "why": "; ".join(reasons) or "no prerequisites"})
    out.sort(key=lambda x: (-x["score"], x["title"].lower()))
    return out[: max(1, limit)]


def foundations(graph: ConceptGraph, area_id: str) -> dict[str, Any]:
    """What an area builds on from outside itself: requires links that leave the area."""
    members = {area_id} | graph.descendants(area_id)
    outside: dict[str, set[str]] = {}
    for cid in members:
        for _, t in graph.targets(graph.concepts[cid], "requires"):
            if t and t not in members:
                outside.setdefault(t, set()).add(graph.concepts[cid].title)
    title = graph.concepts[area_id].title
    result: dict[str, Any] = {
        "area": title, "mapped": bool(outside),
        "foundations": [{"concept": graph.concepts[t].title, "level": graph.concepts[t].level_int,
                         "level_source": graph.concepts[t].level_source, "needed_by": sorted(by)}
                        for t, by in sorted(outside.items())],
    }
    if not outside:
        result["warning"] = (
            f"No foundations mapped for {title}: nothing in it requires anything outside it, so "
            "prerequisite gaps can't be checked. 'No gaps' here means 'nothing to check against'. "
            f"Ask what {title} builds on and add it with pkb_map_area(area, [], reason, foundations=[...]).")
    return result


def find_gaps(graph: ConceptGraph, area: Optional[str] = None) -> list[dict[str, Any]]:
    """Inconsistencies worth one quick question each."""
    ids = scope(graph, area)
    gaps: list[dict[str, Any]] = []

    # 1. Used without its prerequisites: known at 3+ (or 2+ when the prerequisite was never
    #    checked), but a prerequisite is unknown or missing.
    for cid in sorted(ids):
        c = graph.concepts[cid]
        if c.level_int < 2:
            continue
        if c.level_int == 2:
            for _, t in graph.targets(c, "requires"):
                if t is not None and not is_assessed(graph.concepts[t]):
                    p = graph.concepts[t]
                    gaps.append({"kind": "unchecked_foundation", "concept": c.title, "prerequisite": p.title,
                                 "ask": f"{c.title} builds on {p.title}, which was never checked. "
                                        f"Ask one recall question on {p.title}.",
                                 "probe_level": 2, "probe_guide": PROBE_GUIDE[2]})
            continue
        for raw, t in graph.targets(c, "requires"):
            if t is None:
                gaps.append({"kind": "missing_prerequisite", "concept": c.title, "prerequisite": raw,
                             "ask": f"{c.title} requires [[{raw}]], which isn't in the map. Create it, then check it.",
                             "probe_level": None})
            elif graph.concepts[t].level_int < 2:
                p = graph.concepts[t]
                if not is_assessed(p):
                    gaps.append({"kind": "unchecked_foundation", "concept": c.title, "prerequisite": p.title,
                                 "ask": f"{c.title} builds on {p.title}, which was never checked. "
                                        f"Ask one recall question on {p.title}.",
                                 "probe_level": 2, "probe_guide": PROBE_GUIDE[2]})
                    continue
                gaps.append({"kind": "prerequisite", "concept": c.title, "prerequisite": p.title,
                             "ask": f"Level {c.level_int} on {c.title} but {p.title} is at {p.level_int}. "
                                    f"Check {p.title} with one recall question.",
                             "probe_level": 2, "probe_guide": PROBE_GUIDE[2]})

    # 2. Siblings: most of an area is known well, one part is unknown.
    areas = {t for cid in ids for _, t in graph.targets(graph.concepts[cid], "area") if t}
    for a in sorted(areas):
        children = [graph.concepts[s] for s in graph.sources(a, "area") if s in ids]
        known = [ch for ch in children if ch.level_int >= 3]
        if len(known) < 2:
            continue
        for ch in children:
            if ch.level_int <= 1:
                names = " and ".join(k.title for k in known[:2])
                gaps.append({"kind": "sibling", "concept": ch.title, "area": graph.concepts[a].title,
                             "ask": f"You know {names} in {graph.concepts[a].title}. Do you know {ch.title}?",
                             "probe_level": None})

    # 3. Big picture: the parts are known, the area as a whole isn't.
    for a in sorted(areas | {i for i in ids if graph.sources(i, "area")}):
        if a not in ids:
            continue
        area_c = graph.concepts[a]
        children = [graph.concepts[s] for s in graph.sources(a, "area") if s in ids]
        if len(children) >= 2 and sum(ch.level_int >= 3 for ch in children) * 2 >= len(children) and area_c.level_int <= 2:
            gaps.append({"kind": "big_picture", "concept": area_c.title,
                         "ask": f"Most parts of {area_c.title} are known. Can you explain how they fit together: "
                                "what each part is for, and what breaks without it?",
                         "probe_level": 4, "probe_guide": PROBE_GUIDE[4]})
    return gaps


def placement_status(graph: ConceptGraph, ids: set[str]) -> dict[str, Any]:
    assessed = [i for i in ids if is_assessed(graph.concepts[i])]
    by_level = {name: 0 for name in LEVELS.values()}
    for i in assessed:
        by_level[LEVELS[graph.concepts[i].level_int]] += 1
    return {"assessed": len(assessed), "total": len(ids), "by_level": by_level}


def stamp() -> str:
    return now_utc().isoformat()
