"""MCP tools over the vault's git history: what happened to a concept or a link, undo, digest."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Optional

from fastmcp import FastMCP

from pkb.concepts import CONCEPTS_DIR, ConceptGraph, link_target, parse_concept, render_frontmatter, slugify
from pkb.history import History, HistoryError, changes_since, concept_history, edge_history
from pkb.reviews import ReviewStore

NOT_A_REPO = (
    "The vault has no git history: it isn't the top level of its own git repository. "
    "Run `git init` in the vault (pkb init does this) to start recording."
)


def register_history_tools(
    mcp: FastMCP, vault_dir: Path, history: Optional[History] = None
) -> dict[str, Callable[..., Any]]:
    """Register the history tools on mcp and return them by name."""
    hist = history or History(vault_dir)

    def _require() -> None:
        if not hist.enabled:
            raise HistoryError(NOT_A_REPO)

    def _concept_or_ghost(graph: ConceptGraph, name: str):
        """A concept by name; for one that no longer exists, a stand-in at its old path."""
        cid = graph.resolve(name)
        if cid is not None:
            return graph.concepts[cid]
        title = link_target(name).strip()
        return parse_concept(render_frontmatter({"title": title}), f"{CONCEPTS_DIR}/{slugify(title)}.md")

    @mcp.tool()
    async def pkb_history(
        concept: str, since: Optional[str] = None, limit: int = 30, levels_only: bool = False
    ) -> dict[str, Any]:
        """What happened to a concept, newest first: who changed it (which agent, or an
        outside edit), what changed (level, links, the learner's text) and why.

        Args:
            concept: Concept title, alias, or [[link]]. Deleted concepts work by title.
            since: Only changes on or after this date (YYYY-MM-DD).
            limit: Maximum number of entries.
            levels_only: Only changes to the level: how understanding grew. Review grades
                are included.
        """
        _require()
        graph = ConceptGraph.load(vault_dir)
        c = _concept_or_ghost(graph, concept)
        result: dict[str, Any] = {
            "concept": c.title, "exists": c.id in graph.concepts,
            "history": concept_history(hist, c, since=since, limit=limit, levels_only=levels_only),
        }
        if levels_only:
            result["reviews"] = [
                {k: p.get(k) for k in ("ts", "level", "grade", "prior_level", "new_level")}
                for p in ReviewStore(vault_dir).probes(c.id)
            ][-limit:]
        return result

    @mcp.tool()
    async def pkb_edge_history(a: str, b: str) -> dict[str, Any]:
        """Every time a link between two concepts (either direction, any relation) was added
        or removed, oldest first, with who did it and the reason given. Answers "was
        Kubernetes ever linked to Docker, and who removed it and why?"

        Args:
            a: One concept (title, alias, or [[link]]; deleted concepts work by title).
            b: The other concept.
        """
        _require()
        graph = ConceptGraph.load(vault_dir)
        ca, cb = _concept_or_ghost(graph, a), _concept_or_ghost(graph, b)
        events = edge_history(hist, ca, cb)
        current = [
            f"{src.title} {rel} {dst.title}"
            for src, dst in ((ca, cb), (cb, ca)) if src.id in graph.concepts and dst.id in graph.concepts
            for rel in src.links if any(t == dst.id for _, t in graph.targets(src, rel))
        ]
        return {"concepts": [ca.title, cb.title], "linked_now": current, "events": events}

    @mcp.tool()
    async def pkb_restore(commit: str, reason: str) -> dict[str, Any]:
        """Undo one change made through pkb (or one batch of outside edits) with a new commit,
        e.g. an agent removed a link it shouldn't have. Nothing is erased: the undo is
        itself in the history. Find the commit with pkb_history or pkb_edge_history.

        Fails without changing anything when later changes touched the same lines; undo
        those first (newest first).

        Args:
            commit: The commit id shown in history (10 characters is enough).
            reason: Why it's being undone.
        """
        _require()
        if not reason.strip():
            raise ValueError("reason is required")
        new = hist.revert(commit, reason)
        undone = hist.log("-1", new)[0]
        return {"restored": True, "commit": new[:10], "undid": undone.trailers.get("Pkb-Reverts", [""])[0][:10],
                "subject": undone.subject}

    @mcp.tool()
    async def pkb_changes(days: int = 7) -> dict[str, Any]:
        """A digest of how the learner's tree changed recently: new concepts, levels up and
        down, links added and removed, explanations they edited, areas parked, reviews done,
        and who made the changes. Good for a weekly look back.

        Args:
            days: How far back to look.
        """
        _require()
        return changes_since(hist, max(1, days))

    return {
        "pkb_history": pkb_history,
        "pkb_edge_history": pkb_edge_history,
        "pkb_restore": pkb_restore,
        "pkb_changes": pkb_changes,
    }
