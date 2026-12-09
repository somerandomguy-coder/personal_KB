"""MCP tools for the review loop: sessions, recording answers, overrides, history."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, Callable, Optional

from fastmcp import FastMCP

from pkb import reviews
from pkb.concepts import Concept, ConceptGraph, as_link, write_level
from pkb.history import History
from pkb.language_reviews import (
    LANG_PROBE_MINUTES,
    LANGUAGE_SHARE,
    LanguageReviewStore,
    build_language_session,
)
from pkb.reviews import (
    BRIDGE_MINUTES,
    GRADES,
    IMPLICIT_CREDIT_BELOW,
    PASSING,
    PROBE_MINUTES,
    EmbedFn,
    ReviewStore,
    build_session,
    level_outcome,
)


def register_review_tools(
    mcp: FastMCP,
    vault_dir: Path,
    daily_minutes: float = 15.0,
    embed: Optional[EmbedFn] = None,
    history: Optional[History] = None,
) -> dict[str, Callable[..., Any]]:
    """Register the review tools on mcp and return them by name."""
    hist = history or History(vault_dir, enabled=False)

    def _touched(graph: ConceptGraph, c: Concept, outcome: dict[str, Any]) -> list[str]:
        ids = [c.id, *(i["concept"] for i in outcome["inferred"])]
        return ids + [graph.resolve(t) or t for t in outcome["implicit_credit"]]

    def _check_grade(grade: str) -> None:
        if grade not in GRADES:
            raise ValueError(f"grade must be one of {list(GRADES)}, got '{grade}'")

    def _set_level(c: Concept, level: int, source: str, action: str, reason: str) -> None:
        write_level(vault_dir, c, level, source, action, reason)

    def _apply(
        graph: ConceptGraph, store: ReviewStore, c: Concept, probe_level: int, grade: str,
        retention_before: Optional[float], probe_id: str, reason: str, knew_before: bool = False,
    ) -> dict[str, Any]:
        """Apply a probe's grade to the map: level change, implicit credit, inferred prerequisites."""
        fresh = c.met_today or (c.level_int == 0 and not knew_before)
        new_level, new_source, why = level_outcome(c.level_int, c.level_source, probe_level, grade,
                                                   retention_before, fresh=fresh)
        if (new_level, new_source) != (c.level_int, c.level_source):
            _set_level(c, new_level, new_source, "review.level", f"{why}. {reason}")

        prereqs = [graph.concepts[t] for _, t in graph.targets(c, "requires") if t]
        implicit, inferred = [], []
        if grade in PASSING and probe_level >= 3:
            for p in prereqs:
                # Using the prerequisite in a harder task counts as practising it.
                if store.has_implicit(p.id, probe_id):
                    implicit.append(p.title)  # credited before an override; counts again
                    continue
                r = store.retention(p.id)
                if r is not None and r < IMPLICIT_CREDIT_BELOW:
                    store.append(p.id, {
                        "ts": reviews.now_utc().isoformat(), "kind": "implicit", "concept": p.id,
                        "source_concept": c.id, "source_id": probe_id,
                    })
                    implicit.append(p.title)
                if p.level_int < 2:
                    inferred.append({"concept": p.id, "prior_level": p.level_int, "prior_source": p.level_source})
                    _set_level(p, 2, "inferred", "level.infer",
                               f"used it to pass a level-{probe_level} probe on {as_link(c.title)}")

        check = []
        if grade not in PASSING or grade == "hard":
            for p in prereqs:
                r = store.retention(p.id)
                check.append({"concept": p.title, "level": p.level_int, "level_source": p.level_source,
                              "retention": None if r is None else round(r, 3)})
            check.sort(key=lambda x: (x["retention"] if x["retention"] is not None else -1, x["level"]))

        return {
            "previous_level": c.level_int, "new_level": new_level, "new_source": new_source,
            "level_change": why, "implicit_credit": implicit, "inferred": inferred,
            "check_prerequisites": check,
        }

    # --------------------------------------------------------------------------

    @mcp.tool()
    async def pkb_review_session(minutes: Optional[float] = None) -> dict[str, Any]:
        """Build today's review queue: due concepts ranked by forgetting and importance,
        unchecked level claims, about one level-up probe and one bridge between distant
        concepts, interleaved across areas. Follow how_to_run.

        Args:
            minutes: Length of this session. Default: what is left of the daily budget
                (15 minutes). Pass a number to go past the budget when the learner wants to.
        """
        store = ReviewStore(vault_dir)
        lang_store = LanguageReviewStore(vault_dir)
        if minutes is None:
            used = store.minutes_on(date.today()) + lang_store.minutes_on(date.today())
            minutes = max(0.0, daily_minutes - used)
            if minutes < LANG_PROBE_MINUTES:
                return {
                    "queue": [], "est_minutes": 0, "language": {"queue": []},
                    "message": f"Today's review budget ({daily_minutes:g} min) is used up "
                               f"({used:g} min). Nothing piles up: due items wait without penalty. "
                               "Pass minutes to keep going if the learner wants to.",
                }
        # Concepts and Chinese share the budget: language gets a share when items wait.
        language_waiting = build_language_session(vault_dir, 1e9, store=lang_store)["queue"]
        concept_budget = minutes * (1 - LANGUAGE_SHARE) if language_waiting else minutes
        session = build_session(ConceptGraph.load(vault_dir), store, concept_budget, embed=embed)
        language = build_language_session(vault_dir, max(0.0, minutes - session["est_minutes"]),
                                          store=lang_store)
        session["language"] = language
        session["est_minutes"] = round(session["est_minutes"] + language["est_minutes"], 1)
        return session

    @mcp.tool()
    async def pkb_record_review(
        concept: str,
        probe_level: int,
        probe: str,
        answer: str,
        grade: str,
        feedback: str,
        confident: Optional[bool] = None,
        minutes: Optional[float] = None,
        knew_before: bool = False,
        misconception_about: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        """Record the learner's answer to a probe and apply the grade: schedules the next
        review (FSRS) and updates the level. Passing a level-3+ probe gives credit to the
        prerequisites it used; failing lists prerequisites worth one quick check.

        A concept met today (or at level 0) only reaches level 1 ("met"): recall right
        after learning is short-term. Level 2 comes from recall on a later day.

        Args:
            concept: Concept title, alias, or [[link]].
            probe_level: The level the question was aimed at, 2-5.
            probe: The question as asked.
            answer: The learner's answer, verbatim.
            grade: again (wrong or blank), hard (right with big gaps or help), good, easy.
            feedback: What was missing or wrong, as told to the learner.
            confident: Whether the learner said they were sure. A confident wrong answer is
                flagged: those are the errors most worth correcting.
            minutes: Time spent, if known.
            knew_before: The learner knew this before today (e.g. from work), so a pass
                on a level-0 concept counts at the probed level.
            misconception_about: Foundations the answer got wrong, whatever the grade (e.g.
                "a pod is simply a docker container" -> ["Docker"]). Each is put first in
                check_prerequisites; one that isn't linked as a prerequisite yet comes back
                in suggest_links.
        """
        if probe_level not in (2, 3, 4, 5) or isinstance(probe_level, bool):
            raise ValueError("probe_level must be 2-5 (level 1 needs no probe)")
        _check_grade(grade)
        if not answer.strip():
            raise ValueError("answer is required; record a blank answer as '(no answer)' with grade again")

        hist.begin()
        graph = ConceptGraph.load(vault_dir)
        c = graph.get(concept)
        store = ReviewStore(vault_dir)
        retention_before = store.retention(c.id)
        event = store.append(c.id, {
            "ts": reviews.now_utc().isoformat(), "kind": "probe", "concept": c.id,
            "level": probe_level, "probe": probe, "answer": answer, "grade": grade,
            "feedback": feedback, "confident": confident,
            "minutes": minutes if minutes is not None else PROBE_MINUTES[probe_level],
            "retention_before": None if retention_before is None else round(retention_before, 4),
            "prior_level": c.level_int, "prior_source": c.level_source,
            "prior_assessed": c.level_int > 0 or "level_updated" in c.frontmatter,
            **({"knew_before": True} if knew_before else {}),
        })
        outcome = _apply(graph, store, c, probe_level, grade, retention_before, event["id"],
                         f"probe {event['id']}: {probe[:80]}", knew_before)
        store.append(c.id, {
            "ts": event["ts"], "kind": "outcome", "of": event["id"],
            "new_level": outcome["new_level"], "new_source": outcome["new_source"],
            "implicit": outcome["implicit_credit"], "inferred": outcome["inferred"],
        })

        hist.commit("review.probe", f"review {c.id} at level {probe_level}: {grade}",
                    f"{outcome['level_change']}; probe {event['id']}", _touched(graph, c, outcome))
        stats = ReviewStore(vault_dir).stats(c.id)
        result = {
            "review_id": event["id"], "concept": c.title, "grade": grade, **outcome,
            "next_due": stats.due.isoformat(timespec="minutes") if stats else None,
            "retention": round(stats.retention, 3) if stats else None,
        }
        suspects = [s for s in (misconception_about or []) if s.strip()]
        if suspects:
            g = ConceptGraph.load(vault_dir)
            prereq_ids = {t for _, t in g.targets(g.get(c.id), "requires") if t}
            first, links = [], []
            for name in suspects:
                sid = g.resolve(name)
                s = g.concepts.get(sid) if sid else None
                r = store.retention(sid) if sid else None
                first.append({"concept": s.title if s else name, "level": s.level_int if s else None,
                              "level_source": s.level_source if s else None,
                              "retention": None if r is None else round(r, 3), "misconception": True})
                if sid not in prereq_ids:
                    links.append({"source": c.title, "relation": "requires", "target": s.title if s else name,
                                  "exists": s is not None,
                                  "why": "the answer leaned on it with a misconception, and it isn't "
                                         "mapped as a prerequisite"})
            names = {f["concept"] for f in first}
            result["check_prerequisites"] = first + [x for x in result["check_prerequisites"]
                                                     if x["concept"] not in names]
            result["misconception_about"] = [f["concept"] for f in first]
            if links:
                result["suggest_links"] = links
            store.append(c.id, {"ts": event["ts"], "kind": "note", "of": event["id"],
                                "misconception_about": result["misconception_about"]})
        if result["check_prerequisites"]:
            result["next"] = ("Check the foundations: one recall question each, starting with "
                              f"{result['check_prerequisites'][0]['concept']}.")
        if confident and grade == "again":
            result["confident_error"] = (
                "The learner was sure and wrong. Make the correction vivid: contrast their answer "
                "with the right one and ask them to explain the difference in their own words."
            )
        return result

    @mcp.tool()
    async def pkb_override_review(concept: str, review_id: str, grade: str, reason: str) -> dict[str, Any]:
        """Change the grade of the concept's most recent probe, when the learner disagrees
        with it. Undoes the level change the old grade made and applies the new one.

        Args:
            concept: Concept title, alias, or [[link]].
            review_id: The review_id pkb_record_review returned.
            grade: again, hard, good, or easy.
            reason: Why, in the learner's words if possible.
        """
        _check_grade(grade)
        if not reason.strip():
            raise ValueError("reason is required")
        hist.begin()
        graph = ConceptGraph.load(vault_dir)
        c = graph.get(concept)
        store = ReviewStore(vault_dir)
        probes = store.probes(c.id)
        if not probes or probes[-1]["id"] != review_id:
            raise ValueError("Only the concept's most recent probe can be overridden")
        probe = probes[-1]  # carries the latest outcome: new_level, new_source, inferred
        if probe["grade"] == grade:
            return {"changed": False, "message": f"The grade is already {grade}"}

        # Undo: restore the level the probe started from, if nothing else changed it since.
        undone = []
        if (c.level_int, c.level_source) == (probe.get("new_level"), probe.get("new_source")):
            if (c.level_int, c.level_source) != (probe["prior_level"], probe["prior_source"]):
                _set_level(c, probe["prior_level"], probe["prior_source"], "review.override",
                           f"grade of probe {review_id} changed to {grade}: {reason}")
                undone.append(c.title)
        for inf in probe.get("inferred") or []:
            p = graph.concepts.get(inf["concept"])
            if p is not None and (p.level_int, p.level_source) == (2, "inferred"):
                _set_level(p, inf["prior_level"], inf["prior_source"], "review.override",
                           f"inferred from probe {review_id}, whose grade changed to {grade}")
                undone.append(p.title)

        graph = ConceptGraph.load(vault_dir)
        c = graph.get(c.id)
        outcome = _apply(graph, store, c, probe["level"], grade, probe.get("retention_before"), review_id,
                         f"override of probe {review_id}: {reason}", bool(probe.get("knew_before")))
        store.append(c.id, {
            "ts": reviews.now_utc().isoformat(), "kind": "override", "of": review_id,
            "grade": grade, "reason": reason,
            "new_level": outcome["new_level"], "new_source": outcome["new_source"],
            "implicit": outcome["implicit_credit"], "inferred": outcome["inferred"],
        })
        hist.commit("review.override", f"change grade of {c.id} probe {review_id} to {grade}", reason,
                    _touched(graph, c, outcome) + [graph.resolve(t) or t for t in undone])
        stats = ReviewStore(vault_dir).stats(c.id)
        return {
            "changed": True, "review_id": review_id, "concept": c.title,
            "old_grade": probe["grade"], "grade": grade, "undone": undone, **outcome,
            "next_due": stats.due.isoformat(timespec="minutes") if stats else None,
        }

    @mcp.tool()
    async def pkb_record_bridge(
        concept: str, other: str, prompt: str, answer: str, grade: str, feedback: str
    ) -> dict[str, Any]:
        """Record the learner's answer to a bridge prompt (a shared mechanism between two
        concepts). Bridges don't change levels or schedules; a good one is worth a
        related link, which this returns as a suggestion.

        Args:
            concept: First concept.
            other: Second concept.
            prompt: The bridge question as asked.
            answer: The learner's answer, verbatim.
            grade: again, hard, good, or easy.
            feedback: What the agent told the learner.
        """
        _check_grade(grade)
        graph = ConceptGraph.load(vault_dir)
        a, b = graph.get(concept), graph.get(other)
        if a.id == b.id:
            raise ValueError("A bridge needs two different concepts")
        hist.begin()
        event = ReviewStore(vault_dir).append(a.id, {
            "ts": reviews.now_utc().isoformat(), "kind": "bridge", "concept": a.id, "with": b.id,
            "probe": prompt, "answer": answer, "grade": grade, "feedback": feedback,
            "minutes": BRIDGE_MINUTES,
        })
        hist.commit("review.bridge", f"bridge {a.id} <-> {b.id}: {grade}", prompt[:120], [a.id, b.id])
        result: dict[str, Any] = {"review_id": event["id"], "concepts": [a.title, b.title], "grade": grade}
        if grade in PASSING:
            result["suggest"] = (
                f"If the learner agrees, link them: pkb_link('{a.title}', 'related', '{b.title}', "
                "reason=<the shared mechanism in their words>). They may want to add the analogy "
                "to 'Where I've used it' or 'Open questions' in their own words."
            )
        return result

    @mcp.tool()
    async def pkb_review_history(concept: str, limit: int = 20) -> dict[str, Any]:
        """Past probes and bridges for a concept (latest first), with grades after overrides,
        and its current schedule: retention, stability, next due date.

        Args:
            concept: Concept title, alias, or [[link]].
            limit: Maximum number of entries.
        """
        graph = ConceptGraph.load(vault_dir)
        c = graph.get(concept)
        store = ReviewStore(vault_dir)
        entries = [
            {k: p.get(k) for k in ("id", "ts", "level", "probe", "answer", "grade", "feedback",
                                   "confident", "prior_level", "new_level", "overridden")}
            for p in store.probes(c.id)
        ]
        entries += [
            {"id": e["id"], "ts": e["ts"], "bridge_with": e.get("with"), "probe": e.get("probe"),
             "answer": e.get("answer"), "grade": e.get("grade"), "feedback": e.get("feedback")}
            for e in store.events(c.id) if e["kind"] == "bridge"
        ]
        # Latest first; events with the same timestamp keep their file order (reversed).
        order = {id(e): i for i, e in enumerate(entries)}
        entries.sort(key=lambda e: (e["ts"], order[id(e)]), reverse=True)
        stats = store.stats(c.id)
        return {
            **c.summary(),
            "schedule": stats.as_dict() if stats else None,
            "history": entries[: max(1, limit)],
        }

    return {
        "pkb_review_session": pkb_review_session,
        "pkb_record_review": pkb_record_review,
        "pkb_override_review": pkb_override_review,
        "pkb_record_bridge": pkb_record_bridge,
        "pkb_review_history": pkb_review_history,
    }
