"""MCP tools for the concept map.

Agents maintain the map (concepts, links, levels) through these tools. The tools
write frontmatter only: a concept's body is the learner's own explanation and is
never modified here. Every change is recorded in 00-index/log.md with a reason.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Optional

from fastmcp import FastMCP

from pkb.concepts import (
    LEVEL_SOURCES,
    LEVELS,
    RELATIONS,
    SECTIONS,
    STATUSES,
    ConceptGraph,
    append_log,
    as_link,
    create_stub,
    link_target,
    write_level,
    update_frontmatter,
)
from pkb.migration import ALLOWED_DOMAINS
from pkb.history import History
from pkb.reviews import ReviewStore


def register_concept_tools(
    mcp: FastMCP, vault_dir: Path, history: Optional[History] = None
) -> dict[str, Callable[..., Any]]:
    """Register the concept tools on mcp and return them by name."""
    hist = history or History(vault_dir, enabled=False)

    def _graph() -> ConceptGraph:
        return ConceptGraph.load(vault_dir)

    def _check_domain(domain: str) -> None:
        if domain not in ALLOWED_DOMAINS:
            raise ValueError(f"domain must be one of {sorted(ALLOWED_DOMAINS)}, got '{domain}'")

    def _check_relation(relation: str) -> None:
        if relation not in RELATIONS:
            raise ValueError(f"relation must be one of {list(RELATIONS)}, got '{relation}'")

    def _create_stub(title: str, domain: str, extra: Optional[dict[str, Any]] = None) -> str:
        return create_stub(vault_dir, title, domain, extra)

    def _resolve_targets(
        graph: ConceptGraph, names: list[str], create_missing: bool
    ) -> tuple[list[str], list[str]]:
        """Return ([[Title]] links, titles of stubs that must be created). Raises if missing."""
        links: list[str] = []
        missing: list[str] = []
        for name in names:
            target = graph.resolve(name)
            if target is None:
                title = name.strip().strip("[]").strip()
                missing.append(title)
                links.append(as_link(title))
            else:
                links.append(as_link(graph.concepts[target].title))
        if missing and not create_missing:
            raise LookupError(
                f"Unknown concepts: {missing}. Create them first, or pass create_missing=true "
                "to create empty stubs."
            )
        return links, missing

    def _link_view(graph: ConceptGraph, ids: list[str]) -> list[dict[str, Any]]:
        return [graph.concepts[i].summary() for i in ids]

    def _would_cycle(graph: ConceptGraph, source_id: str, target_id: str) -> bool:
        """True if source requires target would close a prerequisite cycle."""
        stack, seen = [target_id], set()
        while stack:
            node = stack.pop()
            if node == source_id:
                return True
            if node in seen:
                continue
            seen.add(node)
            stack.extend(t for _, t in graph.targets(graph.concepts[node], "requires") if t)
        return False

    # --------------------------------------------------------------------------

    @mcp.tool()
    async def pkb_get_concept(concept: str) -> dict[str, Any]:
        """Get one concept from the learning map: level, links in both directions, the
        learner's own explanation, and prerequisites they do not know yet.

        Args:
            concept: Concept title, alias, file stem, or [[link]].
        """
        graph = _graph()
        c = graph.get(concept)

        links: dict[str, list[dict[str, Any]]] = {}
        for relation in RELATIONS:
            entries = []
            for raw, target in graph.targets(c, relation):
                if target is None:
                    entries.append({"target": raw, "exists": False})
                else:
                    entries.append({"target": raw, "exists": True, **graph.concepts[target].summary()})
            links[relation] = entries

        siblings = []
        for _, area in graph.targets(c, "area"):
            if area:
                parts = [graph.concepts[i] for i in graph.sources(area, "area") if i != c.id]
                siblings.append({"area": graph.concepts[area].title,
                                 "others": [p.summary() for p in parts]})
        missing_prereqs = [
            e for e in links["requires"]
            if not e["exists"] or e["level"] < 2
        ]
        return {
            **c.summary(),
            "aliases": c.aliases,
            "in_my_words": c.in_my_words,
            "mechanism": c.mechanism,
            "sections": c.sections,
            "empty_sections": [h for h, _ in SECTIONS if not c.sections.get(h, "").strip()],
            "same_area": siblings,
            "links": links,
            "required_by": _link_view(graph, graph.sources(c.id, "requires")),
            "contains": _link_view(graph, graph.sources(c.id, "area")),
            "related_from": _link_view(graph, graph.sources(c.id, "related")),
            "prerequisites_not_yet_known": missing_prereqs,
            "review": (lambda s: s.as_dict() if s else None)(ReviewStore(vault_dir).stats(c.id)),
            "levels": LEVELS,
        }

    @mcp.tool()
    async def pkb_upsert_concept(
        title: str,
        reason: str,
        domain: Optional[str] = None,
        area: Optional[list[str]] = None,
        requires: Optional[list[str]] = None,
        related: Optional[list[str]] = None,
        contrasts: Optional[list[str]] = None,
        aliases: Optional[list[str]] = None,
        status: Optional[str] = None,
        goal: Optional[bool] = None,
        create_missing: bool = False,
    ) -> dict[str, Any]:
        """Create a concept (as an empty stub for the learner to fill in) or update its map
        metadata. Never writes the learner's explanation.

        Lists you pass replace that field; fields you omit are left alone. Use pkb_link /
        pkb_unlink to add or remove a single link. Levels are set with pkb_set_level.

        Args:
            title: Concept title (also matches an existing alias or file stem).
            reason: Why this change is being made; recorded in the vault log.
            domain: programming-ai, psychology-philosophy, languages, or general. Default general.
            area: Bigger-picture concepts this belongs to, e.g. ["Deployment"].
            requires: Prerequisite concepts.
            related: Same-level neighbours.
            contrasts: Concepts it is easily confused with.
            aliases: Other names.
            status: active or parked (parked areas are not suggested).
            goal: true marks something the learner wants to reach; its area and prerequisites
                rank first in pkb_frontier. false clears it.
            create_missing: Create empty stubs for linked concepts that do not exist yet.
        """
        if not reason.strip():
            raise ValueError("reason is required")
        if status is not None and status not in STATUSES:
            raise ValueError(f"status must be one of {list(STATUSES)}")
        if domain is not None:
            _check_domain(domain)

        graph = _graph()
        existing_id = graph.resolve(title)
        effective_domain = domain or (
            graph.concepts[existing_id].domain if existing_id else "general"
        )

        updates: dict[str, Any] = {}
        to_create: list[str] = []
        for relation, names in (("area", area), ("requires", requires),
                                ("related", related), ("contrasts", contrasts)):
            if names is None:
                continue
            named = {n.strip().strip("[]").strip().lower() for n in names}
            if title.strip().lower() in named or (
                existing_id is not None and existing_id in {graph.resolve(n) for n in names}
            ):
                raise ValueError(f"{relation}: a concept cannot link to itself")
            links, missing = _resolve_targets(graph, names, create_missing)
            updates[relation] = links or None
            to_create.extend(m for m in missing if m not in to_create)
        if aliases is not None:
            updates["aliases"] = list(aliases) or None
        if status is not None:
            updates["status"] = status
        if goal is not None:
            updates["goal"] = True if goal else None
        if domain is not None:
            updates["domain"] = domain

        hist.begin()
        created_stubs = [_create_stub(t, effective_domain) for t in to_create if t.lower() != title.strip().lower()]

        if existing_id is None:
            extra = {k: v for k, v in updates.items() if v is not None and k != "domain"}
            path = _create_stub(title.strip(), effective_domain, extra)
            created = True
        else:
            path = graph.concepts[existing_id].path
            if updates:
                update_frontmatter(vault_dir / path, updates)
            created = False

        changed = ", ".join(sorted(updates)) or "nothing"
        append_log(
            vault_dir,
            "concept.create" if created else "concept.update",
            f"{as_link(title.strip())} ({changed})"
            + (f"; stubs: {', '.join(as_link(t) for t in to_create)}" if to_create else ""),
            reason,
        )
        c = _graph().get(path.rsplit("/", 1)[-1].removesuffix(".md"))
        stub_ids = [p.rsplit("/", 1)[-1].removesuffix(".md") for p in created_stubs]
        hist.commit("concept.create" if created else "concept.update",
                    f"{'create' if created else 'update'} concept {c.id} ({changed})", reason, [c.id, *stub_ids])
        return {"created": created, "concept": c.summary(), "created_stubs": created_stubs}

    @mcp.tool()
    async def pkb_link(
        source: str,
        relation: str,
        target: str,
        reason: str,
        create_missing: bool = False,
    ) -> dict[str, Any]:
        """Add one link to the concept map, e.g. Kubernetes requires Docker.

        Args:
            source: The concept the link starts from.
            relation: requires (prerequisite), area (belongs to), related, or contrasts.
            target: The concept it points to.
            reason: Why; recorded in the vault log.
            create_missing: Create an empty stub for target if it does not exist.
        """
        _check_relation(relation)
        if not reason.strip():
            raise ValueError("reason is required")
        hist.begin()
        graph = _graph()
        src = graph.get(source)
        target_id = graph.resolve(target)
        if target_id is None:
            if not create_missing:
                raise LookupError(f"No concept named '{target}'. Pass create_missing=true to create a stub.")
            _create_stub(target.strip().strip("[]").strip(), src.domain)
            graph = _graph()
            src = graph.get(source)
            target_id = graph.resolve(target)
        assert target_id is not None
        if target_id == src.id:
            raise ValueError("A concept cannot link to itself")
        if any(t == target_id for _, t in graph.targets(src, relation)):
            return {"changed": False, "message": f"{src.title} already {relation} {graph.concepts[target_id].title}"}
        if relation == "requires" and _would_cycle(graph, src.id, target_id):
            raise ValueError(
                f"{graph.concepts[target_id].title} already (indirectly) requires {src.title}; "
                "adding this would create a prerequisite cycle"
            )

        current = [as_link(r) for r in src.links[relation]]
        target_title = graph.concepts[target_id].title
        update_frontmatter(vault_dir / src.path, {relation: current + [as_link(target_title)]})
        append_log(vault_dir, f"link.add.{relation}", f"{as_link(src.title)} → {as_link(target_title)}", reason)
        hist.commit("edge.add", f"add edge {src.id} -{relation}-> {target_id}", reason,
                    [src.id, target_id], edges=[(src.id, relation, target_id)])
        return {"changed": True, "source": src.title, "relation": relation, "target": target_title}

    @mcp.tool()
    async def pkb_unlink(source: str, relation: str, target: str, reason: str) -> dict[str, Any]:
        """Remove one link from the concept map.

        Args:
            source: The concept the link starts from.
            relation: requires, area, related, or contrasts.
            target: The concept it points to.
            reason: Why; recorded in the vault log.
        """
        _check_relation(relation)
        if not reason.strip():
            raise ValueError("reason is required")
        graph = _graph()
        src = graph.get(source)
        target_id = graph.resolve(target)
        wanted = target.strip().strip("[]").strip().lower()
        kept, removed = [], []
        for raw, resolved in graph.targets(src, relation):
            if (target_id is not None and resolved == target_id) or raw.lower() == wanted:
                removed.append(raw)
            else:
                kept.append(as_link(raw))
        if not removed:
            raise LookupError(f"{src.title} has no {relation} link to '{target}'")
        hist.begin()
        update_frontmatter(vault_dir / src.path, {relation: kept or None})
        append_log(vault_dir, f"link.remove.{relation}", f"{as_link(src.title)} ✕ {as_link(removed[0])}", reason)
        gone = target_id or link_target(removed[0]).lower()
        hist.commit("edge.remove", f"remove edge {src.id} -{relation}-> {gone}", reason,
                    [src.id, gone], edges=[(src.id, relation, gone)])
        return {"changed": True, "source": src.title, "relation": relation, "removed": removed}

    @mcp.tool()
    async def pkb_set_level(concept: str, level: int, source: str, reason: str) -> dict[str, Any]:
        """Record the learner's level on a concept.

        Levels: 0 unknown, 1 heard of, 2 remember (can recall it unaided), 3 use (can apply
        it to a typical case), 4 know why (purpose, trade-offs, when not to use it),
        5 deep (mechanism, predicts new cases, connects to other domains).

        Args:
            concept: Concept title, alias, or [[link]].
            level: 0-5.
            source: claimed (learner says so), inferred (deduced from related concepts),
                or verified (learner passed a check at this level).
            reason: The evidence, e.g. the question asked and how they answered.
        """
        if level not in LEVELS or isinstance(level, bool):
            raise ValueError("level must be an integer 0-5")
        if source not in LEVEL_SOURCES:
            raise ValueError(f"source must be one of {list(LEVEL_SOURCES)}")
        if not reason.strip():
            raise ValueError("reason is required")
        graph = _graph()
        c = graph.get(concept)
        hist.begin()
        write_level(vault_dir, c, level, source, "level.set", reason)
        hist.commit("level.set", f"set level {c.id} {c.level_int} -> {level} ({source})", reason, [c.id])
        return {"concept": c.title, "previous_level": c.level_int, "level": level,
                "level_name": LEVELS[level], "source": source}

    @mcp.tool()
    async def pkb_concept_map(area: Optional[str] = None, include_parked: bool = False) -> dict[str, Any]:
        """Overview of the learning map: concepts with levels, and the links between them.

        Args:
            area: Limit to one area concept and everything under it (plus prerequisites
                those concepts point to outside the area, marked external).
            include_parked: Include concepts with status parked.
        """
        graph = _graph()
        if area is not None:
            root = graph.get(area)
            inside = {root.id} | graph.descendants(root.id)
        else:
            inside = set(graph.concepts)
        if not include_parked:
            inside = {i for i in inside if graph.concepts[i].status != "parked"}

        edges, external = [], set()
        for cid in sorted(inside):
            for relation in RELATIONS:
                for _, target in graph.targets(graph.concepts[cid], relation):
                    if target is None:
                        continue
                    edges.append({"source": cid, "relation": relation, "target": target})
                    if target not in inside:
                        external.add(target)

        store = ReviewStore(vault_dir)

        def node(i: str, is_external: bool) -> dict[str, Any]:
            r = store.retention(i)
            return {**graph.concepts[i].summary(), "external": is_external,
                    "retention": None if r is None else round(r, 3)}

        nodes = [node(i, False) for i in sorted(inside)] + [node(i, True) for i in sorted(external)]
        by_level = {name: 0 for name in LEVELS.values()}
        for i in inside:
            by_level[LEVELS[graph.concepts[i].level_int]] += 1
        return {"nodes": nodes, "edges": edges, "concepts_by_level": by_level, "total": len(inside)}

    return {
        "pkb_get_concept": pkb_get_concept,
        "pkb_upsert_concept": pkb_upsert_concept,
        "pkb_link": pkb_link,
        "pkb_unlink": pkb_unlink,
        "pkb_set_level": pkb_set_level,
        "pkb_concept_map": pkb_concept_map,
    }
