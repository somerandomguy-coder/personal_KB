"""Data for the concept-map view: the learner's tree now, or at any point in its history."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from pkb.concepts import CONCEPTS_DIR, LEVELS, RELATIONS, ConceptGraph, parse_concept
from pkb.history import History
from pkb.onboarding import frontier, is_goal
from pkb.reviews import ReviewStore, is_parked, now_utc


def graph_at(vault: Path, hist: History, rev: str) -> ConceptGraph:
    """The concept graph as it was at a commit."""
    concepts = []
    for path, text in sorted(hist.files_at(rev, CONCEPTS_DIR).items()):
        if not path.endswith(".md"):
            continue
        try:
            concepts.append(parse_concept(text, path))
        except ValueError:
            continue
    return ConceptGraph(vault, concepts, [])


def streak(store: ReviewStore, today: Optional[date] = None) -> int:
    """Consecutive days with at least one review, ending today (or yesterday: not broken yet)."""
    today = today or datetime.now().date()
    days = {
        datetime.fromisoformat(e["ts"]).astimezone().date()
        for cid in store.concept_ids() for e in store.events(cid) if e["kind"] in ("probe", "bridge")
    }
    day = today if today in days else today - timedelta(days=1)
    n = 0
    while day in days:
        n += 1
        day -= timedelta(days=1)
    return n


def concept_map_data(vault: Path, hist: Optional[History] = None, at: Optional[str] = None) -> dict[str, Any]:
    """Nodes (level, retention, frontier, areas), edges and a summary bar."""
    hist = hist or History(vault)
    historic = at is not None
    graph = graph_at(vault, hist, at) if historic else ConceptGraph.load(vault)
    store = ReviewStore(vault)
    now = now_utc()
    ready = {c["id"] for c in frontier(graph, None, limit=10**6)}
    end_of_today = datetime.combine(datetime.now().date() + timedelta(days=1), datetime.min.time()).astimezone()

    nodes, due_today = [], 0
    for c in sorted(graph.concepts.values(), key=lambda c: c.title.lower()):
        stats = None if historic else store.stats(c.id, now)
        if stats is not None and stats.due <= end_of_today:
            due_today += 1
        nodes.append({
            "id": c.id, "title": c.title, "path": c.path, "domain": c.domain,
            "level": c.level_int, "level_name": LEVELS[c.level_int], "level_source": c.level_source,
            "status": c.status, "parked": is_parked(graph, c.id), "goal": is_goal(c), "external": c.external,
            "retention": None if stats is None else round(stats.retention, 3),
            "due": None if stats is None else stats.due.isoformat(timespec="minutes"),
            "frontier": c.id in ready,
            "areas": [t for _, t in graph.targets(c, "area") if t],
            "has_explanation": bool(c.in_my_words or c.mechanism),
        })
    edges = [
        {"source": c.id, "target": t, "relation": rel}
        for c in graph.concepts.values() for rel in RELATIONS for _, t in graph.targets(c, rel) if t
    ]
    by_level = {name: 0 for name in LEVELS.values()}
    for n in nodes:
        by_level[n["level_name"]] += 1
    areas = sorted({a for n in nodes for a in n["areas"]})
    return {
        "at": at, "nodes": nodes, "edges": edges,
        "areas": [{"id": a, "title": graph.concepts[a].title} for a in areas if a in graph.concepts],
        "summary": {
            "total": len(nodes), "by_level": by_level, "ready_to_learn": len(ready),
            "due_today": None if historic else due_today,
            "streak_days": None if historic else streak(store),
        },
    }


def timeline(hist: History, limit: int = 500) -> list[dict[str, Any]]:
    """Commits that changed concepts, oldest first: the stops of the time slider."""
    commits = hist.log(f"-{limit}", paths=[CONCEPTS_DIR])
    return [{"commit": c.hash, "date": c.date, "subject": c.subject, "actor": c.actor or c.author}
            for c in reversed(commits)]
