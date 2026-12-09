"""MCP tools for onboarding: mapping an area, adaptive placement, frontier and gaps."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Optional

from fastmcp import FastMCP

from pkb.concepts import (
    LEVELS,
    ConceptGraph,
    append_log,
    as_link,
    create_stub,
    link_target,
    update_frontmatter,
    write_level,
)
from pkb.history import History
from pkb.migration import ALLOWED_DOMAINS
from pkb.onboarding import (
    LEVEL_CHOICES,
    MAX_PLACEMENT_QUESTIONS,
    PlacementLog,
    calibration,
    find_gaps,
    foundations as area_foundations,
    frontier,
    implied_by_claim,
    placement_candidates,
    placement_status,
    scope,
    stamp,
)
from pkb.reviews import PROBE_GUIDE, ReviewStore

_EXTRA_RELATIONS = ("requires", "related", "contrasts")


def _key(name: str) -> str:
    return link_target(name).strip().lower()


def _find_cycle(edges: dict[str, set[str]]) -> Optional[list[str]]:
    state: dict[str, int] = {}
    path: list[str] = []

    def visit(node: str) -> Optional[list[str]]:
        state[node] = 1
        path.append(node)
        for nxt in edges.get(node, ()):
            if state.get(nxt) == 1:
                return path[path.index(nxt):] + [nxt]
            if nxt not in state:
                found = visit(nxt)
                if found:
                    return found
        state[node] = 2
        path.pop()
        return None

    for node in list(edges):
        if node not in state:
            found = visit(node)
            if found:
                return found
    return None


def register_onboarding_tools(
    mcp: FastMCP, vault_dir: Path, history: Optional[History] = None
) -> dict[str, Callable[..., Any]]:
    """Register the onboarding tools on mcp and return them by name."""
    hist = history or History(vault_dir, enabled=False)

    @mcp.tool()
    async def pkb_map_area(
        area: str,
        concepts: list[dict[str, Any]],
        reason: str,
        domain: Optional[str] = None,
        parent: Optional[str] = None,
        foundations: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        """Lay out the concepts of an area in one call, as empty stubs: the map of a topic the
        learner is starting on ("map out Kubernetes"). Existing concepts are reused and get
        the new links added; nothing is removed and no explanation is written.

        Keep maps small (5-20 concepts) and honest: a `requires` link means "can't really
        use this without that", not "usually learned after". Then run placement.

        Args:
            area: The area concept, e.g. "Deployment". Created if missing.
            concepts: [{"title": "Kubernetes", "requires": ["Docker"], "related": [...],
                "contrasts": [...], "aliases": [...], "area": "Container orchestration"}].
                "area" defaults to the area above; it may name another concept in the list
                to nest a sub-area. Prerequisites not in the list are created as stubs.
            reason: Why this map is being made; recorded in the vault log.
            domain: programming-ai, psychology-philosophy, languages, or general.
            parent: An area this area belongs to, if any.
            foundations: What the area builds on from outside itself (Kubernetes: containers,
                Linux networking, YAML). The area concept requires each; missing ones become
                stubs. Without any, the result warns: gaps in foundations can't be found.
        """
        if not reason.strip():
            raise ValueError("reason is required")
        if domain is not None and domain not in ALLOWED_DOMAINS:
            raise ValueError(f"domain must be one of {sorted(ALLOWED_DOMAINS)}")
        for item in concepts:
            if not isinstance(item, dict) or not str(item.get("title", "")).strip():
                raise ValueError("every concept needs a title")
            unknown = set(item) - {"title", "area", "aliases", *_EXTRA_RELATIONS}
            if unknown:
                raise ValueError(f"unknown keys for {item['title']}: {sorted(unknown)}")

        graph = ConceptGraph.load(vault_dir)
        area_id = graph.resolve(area)
        effective_domain = domain or (graph.concepts[area_id].domain if area_id else "general")
        if foundations:
            # The area itself requires its foundations; they stay outside the area.
            concepts = [*concepts]
            own = next((i for i in concepts if _key(i["title"]) == _key(area)), None)
            if own is None:
                concepts.append({"title": area, "area": parent or None, "requires": list(foundations)})
            else:
                own["requires"] = [*(own.get("requires") or []), *foundations]

        # Map every name to one key: an existing id, or the new title's lower-case form.
        def ident(name: str) -> str:
            resolved = graph.resolve(name)
            return resolved if resolved is not None else _key(name)

        titles: dict[str, str] = {}  # key -> display title for new concepts
        for name in [area, *(i["title"] for i in concepts)]:
            titles.setdefault(ident(name), link_target(name).strip())
        for item in concepts:
            for rel in _EXTRA_RELATIONS:
                for name in item.get(rel) or []:
                    titles.setdefault(ident(name), link_target(name).strip())

        # Refuse prerequisite cycles before writing anything.
        edges: dict[str, set[str]] = {
            cid: {t for _, t in graph.targets(c, "requires") if t} for cid, c in graph.concepts.items()
        }
        for item in concepts:
            src = ident(item["title"])
            for name in item.get("requires") or []:
                if ident(name) == src:
                    raise ValueError(f"{item['title']} cannot require itself")
                edges.setdefault(src, set()).add(ident(name))
        cycle = _find_cycle(edges)
        if cycle:
            names = [graph.concepts[k].title if k in graph.concepts else titles.get(k, k) for k in cycle]
            raise ValueError("These requires links form a cycle: " + " → ".join(names))

        hist.begin()
        created: list[str] = []
        ids: dict[str, str] = {k: k for k in graph.concepts}  # key -> concept id

        def ensure(key: str, area_title: Optional[str]) -> str:
            """Concept id for key, creating an empty stub if needed."""
            if key not in ids:
                extra = {"area": [as_link(area_title)]} if area_title else None
                path = create_stub(vault_dir, titles[key], effective_domain, extra)
                ids[key] = path.rsplit("/", 1)[-1].removesuffix(".md")
                created.append(titles[key])
            return ids[key]

        area_id = ensure(ident(area), link_target(parent) if parent else None)
        for item in concepts:
            ensure(ident(item["title"]), link_target(item.get("area") or area))
        # Linked concepts outside the list become stubs without an area: they belong elsewhere.
        outside = [titles[k] for k in titles if k not in ids]
        for k in list(titles):
            ensure(k, None)

        # Add the links. Existing links are kept; nothing is removed.
        g = ConceptGraph.load(vault_dir)
        updated: list[str] = []
        for item in concepts:
            c = g.concepts[ids[ident(item["title"])]]
            changes: dict[str, Any] = {}
            wanted = {"area": [item.get("area") or area], **{rel: item.get(rel) or [] for rel in _EXTRA_RELATIONS}}
            for rel, names in wanted.items():
                have = {t for _, t in g.targets(c, rel) if t}
                links = [as_link(r) for r in c.links.get(rel, [])]
                for name in names:
                    tid = ids.get(ident(name))
                    if tid is None or tid == c.id or tid in have:
                        continue
                    links.append(as_link(g.concepts[tid].title))
                    have.add(tid)
                if len(links) != len(c.links.get(rel, [])):
                    changes[rel] = links
            if item.get("aliases"):
                merged = list(dict.fromkeys([*c.aliases, *item["aliases"]]))
                if merged != c.aliases:
                    changes["aliases"] = merged
            if changes:
                update_frontmatter(vault_dir / c.path, changes)
                if c.title not in created:
                    updated.append(c.title)

        append_log(
            vault_dir, "map.area",
            f"{as_link(g.concepts[area_id].title)}: "
            f"{len(created)} created, {len(updated)} updated",
            reason,
        )
        touched = [ids[k] for k in ids if k not in graph.concepts] + [g.resolve(t) or t for t in updated]
        hist.commit("map.area", f"map area {area_id}: {len(created)} created, {len(updated)} updated",
                    reason, [area_id, *touched])
        final = ConceptGraph.load(vault_dir)
        lint = [i.message for i in final.lint() if i.severity != "info"]
        result = {"area": g.concepts[area_id].title, "created": created, "updated": updated,
                  "prerequisite_stubs_outside_area": outside, "lint": lint}
        found = area_foundations(final, area_id)
        result["foundations"] = [f["concept"] for f in found["foundations"]]
        if not found["mapped"]:
            result["foundations_warning"] = (
                f"{found['area']} requires nothing outside itself. Is that right? Most areas build on "
                "something (Kubernetes: containers, Linux networking, YAML). Ask the learner what it "
                "builds on, then call pkb_map_area again with foundations=[...]. Without them, gaps "
                "in the foundations can't be found.")
        return result

    @mcp.tool()
    async def pkb_placement_next(area: str, max_questions: int = MAX_PLACEMENT_QUESTIONS) -> dict[str, Any]:
        """Adaptive onboarding for an area: the next concept to ask the learner about, chosen
        so one answer settles as many others as possible (hubs before leaves). Ask how well
        they know it using `choices`, then call pkb_placement_claim. Repeat until done.

        Args:
            area: The area to place the learner in (map it first with pkb_map_area).
            max_questions: Stop after this many questions in this area.
        """
        graph = ConceptGraph.load(vault_dir)
        root = graph.get(area)
        ids = scope(graph, root.id)
        log = PlacementLog(vault_dir)
        asked = log.questions_in(root.id)
        status = placement_status(graph, ids)
        candidates = placement_candidates(graph, ids)
        calib = calibration(ReviewStore(vault_dir))
        if not candidates or asked >= max_questions:
            return {
                "done": True, "area": root.title, "questions_asked": asked, **status,
                "calibration": calib,
                "ready_to_learn": frontier(graph, root.id, limit=5),
                "gaps": find_gaps(graph, root.id)[:5],
                "next_step": "Summarise what they know, then offer one concept from ready_to_learn. Don't push a path.",
            }
        pick = candidates[0]
        c = graph.concepts[pick["id"]]
        return {
            "done": False, "area": root.title, "questions_asked": asked, **status,
            "remaining_unassessed": len(candidates),
            "concept": c.title,
            "ask": f"How well do you know {c.title}?",
            "choices": LEVEL_CHOICES,
            "why_this_one": f"knowing it settles {pick['settles_if_known']} prerequisite(s); not knowing it "
                            f"settles {pick['settles_if_unknown']} concept(s) that build on it",
            "calibration": calib["verdict"],
        }

    @mcp.tool()
    async def pkb_placement_claim(
        concept: str, level: int, area: Optional[str] = None, note: str = ""
    ) -> dict[str, Any]:
        """Record the learner's self-assessed level during placement, infer what it implies
        for other unassessed concepts, and say whether to check this claim with a probe now.

        Inference: claiming level 3+ ("can use it") implies its prerequisites are at least
        level 2; claiming level 0-1 implies concepts that require it are not known yet.
        Inferred levels are marked `inferred`, never `verified`.

        Args:
            concept: The concept asked about.
            level: 0-5, the learner's own choice from pkb_placement_next's choices.
            area: The placement area (for progress counting).
            note: Anything the learner said that qualifies the claim.
        """
        if level not in LEVELS or isinstance(level, bool):
            raise ValueError("level must be an integer 0-5")
        graph = ConceptGraph.load(vault_dir)
        c = graph.get(concept)
        area_id = graph.get(area).id if area else None
        if c.level_source == "verified":
            return {"concept": c.title, "changed": False,
                    "message": f"{c.title} is already verified at level {c.level_int}. A probe "
                               "(pkb_record_review) is what changes a verified level."}

        ids = scope(graph, area_id) | {c.id} | graph.prerequisites(c.id) | graph.dependents(c.id)
        implied = implied_by_claim(graph, c.id, level, ids)
        hist.begin()
        write_level(vault_dir, c, level, "claimed", "placement.claim",
                    f"self-assessed: {LEVEL_CHOICES[level]}" + (f"; {note}" if note else ""))
        inferred: dict[str, list[str]] = {}
        for implied_level, members in implied.items():
            why = (f"{c.title} claimed at level {level}: its prerequisites must be known"
                   if implied_level == 2 else f"{c.title} is not known yet, so what builds on it isn't either")
            for mid in sorted(members):
                m = graph.concepts[mid]
                write_level(vault_dir, m, implied_level, "inferred", "placement.infer", why)
                inferred.setdefault(LEVELS[implied_level], []).append(m.title)

        log = PlacementLog(vault_dir)
        calib = calibration(ReviewStore(vault_dir))
        verify = level >= 2 and log.claims_since_check() + 1 >= calib["check_every"]
        log.append({"ts": stamp(), "area": area_id, "concept": c.id, "level": level, "verify": verify})

        hist.commit("placement.claim", f"placement: {c.id} claimed at level {level}",
                    note or LEVEL_CHOICES[level], [c.id, *(m for members in implied.values() for m in sorted(members))])
        result: dict[str, Any] = {"concept": c.title, "changed": True, "level": level,
                                  "level_name": LEVELS[level], "inferred": inferred}
        if verify:
            result["check_now"] = {
                "probe_level": level, "probe_guide": PROBE_GUIDE[level],
                "how": "Ask one probe at this level now, before the next placement question. Grade it and "
                       "record it with pkb_record_review: that verifies or corrects the claim and "
                       "trains calibration.",
            }
        return result

    @mcp.tool()
    async def pkb_frontier(area: Optional[str] = None, limit: int = 10) -> dict[str, Any]:
        """What the learner is ready to learn: concepts they don't know yet whose prerequisites
        they know (level 2+). Ranked by goals, what each unlocks, and how much of its area
        they already know. Offer, don't prescribe; parked areas never appear.

        Args:
            area: Limit to one area (and what it requires).
            limit: Maximum number of suggestions.
        """
        graph = ConceptGraph.load(vault_dir)
        area_id = graph.get(area).id if area else None
        return {"ready_to_learn": frontier(graph, area_id, limit)}

    @mcp.tool()
    async def pkb_find_gaps(area: Optional[str] = None) -> dict[str, Any]:
        """Gaps worth one quick question each: concepts used without their prerequisites,
        one unknown part in an otherwise known area ("you know coding and testing; do you
        know deployment?"), and areas whose parts are known but not the big picture.

        Args:
            area: Limit to one area (and what it requires).
        """
        graph = ConceptGraph.load(vault_dir)
        area_id = graph.get(area).id if area else None
        result: dict[str, Any] = {"gaps": find_gaps(graph, area_id), "calibration": calibration(ReviewStore(vault_dir))}
        if area_id:
            result["foundations"] = area_foundations(graph, area_id)
        else:
            tops = [cid for cid, c in graph.concepts.items()
                    if graph.sources(cid, "area") and not any(t for _, t in graph.targets(c, "area"))]
            unmapped = [graph.concepts[a].title for a in sorted(tops) if not area_foundations(graph, a)["mapped"]]
            if unmapped:
                result["areas_without_foundations"] = unmapped
                result["warning"] = ("These areas have no foundations mapped, so their prerequisite gaps "
                                     "can't be checked: " + ", ".join(unmapped) + ". Call pkb_find_gaps(area) "
                                     "for details.")
        if not result["gaps"] and (result.get("warning") or result.get("foundations", {}).get("warning")):
            result["message"] = "No gaps found, but only because some foundations aren't mapped. See warning."
        return result

    return {
        "pkb_map_area": pkb_map_area,
        "pkb_placement_next": pkb_placement_next,
        "pkb_placement_claim": pkb_placement_claim,
        "pkb_frontier": pkb_frontier,
        "pkb_find_gaps": pkb_find_gaps,
    }
