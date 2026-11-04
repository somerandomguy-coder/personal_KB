"""FastMCP Server & Socratic Cognitive Tool Suite for the AI-Native Personal Knowledge Base."""

from __future__ import annotations

from datetime import date
import json
import os
from pathlib import Path
import re
import time
from typing import Any, Callable, Optional, Sequence
import urllib.error
import urllib.request

from fastmcp import FastMCP

from pkb.config import PKBConfig
from pkb.migration import MigrationEngine
from pkb.models import QueryRequest, QueryResponse
from pkb.parser import VaultParser
from pkb.projections.base import IProjectionEngine
from pkb.projections.hipporag import HippoRAGProjection
from pkb.projections.hybrid_baseline import HybridBaselineProjection
from pkb.sync_ledger import SyncLedger


class AwaitableList(list):
    """List that can be awaited as a coroutine or iterated synchronously."""

    def __await__(self):
        async def _coro():
            return self

        return _coro().__await__()


class AwaitableObject:
    """Object wrapper that delegates attribute access and supports __await__."""

    def __init__(self, obj: Any) -> None:
        self._obj = obj

    def __getattr__(self, name: str) -> Any:
        return getattr(self._obj, name)

    def __await__(self):
        async def _coro():
            return self._obj

        return _coro().__await__()


class PKBFastMCP(FastMCP):
    """FastMCP subclass optimized for dual sync/async tool introspection and PKB extensions."""

    def __init__(self, name: str = "pkb-server", **kwargs: Any) -> None:
        super().__init__(name, **kwargs)
        self.config: Optional[PKBConfig] = None
        self.ledger: Optional[SyncLedger] = None
        self.projections: dict[str, IProjectionEngine] = {}
        self.migration_engine: Optional[MigrationEngine] = None
        self.tools: dict[str, Callable[..., Any]] = {}

    def list_tools(self, *args: Any, **kwargs: Any) -> Any:
        """Return registered tools as an AwaitableList for sync iteration and async await."""
        tools = [
            c
            for c in self._local_provider._components.values()
            if hasattr(c, "name")
        ]
        return AwaitableList(tools)

    def get_tool(self, name: str, *args: Any, **kwargs: Any) -> Any:
        """Retrieve registered tool by name with dual sync attribute access and awaitable support."""
        for c in self._local_provider._components.values():
            if getattr(c, "name", None) == name:
                return AwaitableObject(c)
        raise KeyError(f"Tool not found: {name}")


def create_pkb_mcp_server(
    vault_path: Path | None = None,
    mock_projections: bool = False,
    server_name: str = "pkb-server",
) -> PKBFastMCP:
    """Initialize FastMCP server exposing Socratic cognitive tools for Claude Code, Antigravity, and local LLMs.

    Args:
        vault_path: Path to the root Obsidian Markdown vault directory.
        mock_projections: Whether to use fast deterministic mock embeddings for testing.
        server_name: Name of the FastMCP server instance.

    Returns:
        Configured PKBFastMCP server instance with all cognitive tools registered.
    """
    if vault_path is not None:
        vault_dir = Path(vault_path).resolve()
        config = PKBConfig(vault_path=vault_dir)
    else:
        config = PKBConfig()
        vault_dir = config.vault_path.resolve()

    internal_dir = (config.internal_dir or (vault_dir / ".pkb")).resolve()
    internal_dir.mkdir(parents=True, exist_ok=True)
    projections_dir = internal_dir / "projections"
    projections_dir.mkdir(parents=True, exist_ok=True)

    # 1. Initialize Sync Ledger
    ledger_path = internal_dir / "sync_ledger.db"
    ledger = SyncLedger(ledger_path)

    # 2. Initialize Projections (Hybrid & HippoRAG 2 PPR)
    hybrid_path = projections_dir / "hybrid.db"
    hippo_path = projections_dir / "hipporag.json"

    if mock_projections:
        hybrid = HybridBaselineProjection(
            hybrid_path,
            use_mock_embeddings=True,
        )
        hippo = HippoRAGProjection(
            hippo_path,
            use_mock_embeddings=True,
            use_mock_extractor=True,
        )
    else:
        hybrid = HybridBaselineProjection(
            hybrid_path,
            embedding_model=config.embedding_model,
        )
        hippo = HippoRAGProjection(
            hippo_path,
            embedding_model=config.embedding_model,
        )

    projections: dict[str, IProjectionEngine] = {
        "hybrid": hybrid,
        "hipporag": hippo,
    }

    # 3. Initialize Migration & Rebuild Engine
    migration_engine = MigrationEngine(
        vault_root=vault_dir,
        ledger=ledger,
        projections=projections,
    )

    # 4. Instantiate FastMCP Server
    mcp = PKBFastMCP(name=server_name)

    _initialized = False

    async def _ensure_projections_ready() -> None:
        nonlocal _initialized
        if not _initialized:
            await hybrid.init()
            await hippo.init()
            _initialized = True
        await migration_engine.sync_all()

    # --------------------------------------------------------------------------
    # Tool 1: pkb_search
    # --------------------------------------------------------------------------
    @mcp.tool()
    async def pkb_search(
        query: str,
        mode: str = "associative",
        top_k: int = 5,
        domain_filter: Optional[str] = None,
    ) -> dict[str, Any]:
        """Search the PKB using associative HippoRAG 2 PPR or exact/vector/hybrid retrieval.

        Args:
            query: The search query text.
            mode: Retrieval mode: 'associative' (HippoRAG 2 PPR), 'exact' (BM25), 'vector', or 'hybrid' (RRF).
            top_k: Maximum number of matches to return.
            domain_filter: Optional domain category to filter results ('programming-ai', 'psychology-philosophy', etc.).

        Returns:
            Dict containing ranked matches, associative multi-hop bridges, and query execution metrics.
        """
        await _ensure_projections_ready()

        request = QueryRequest(
            query=query,
            mode=mode,
            top_k=top_k,
            domain_filter=domain_filter,
        )

        if mode == "associative":
            response: QueryResponse = await hippo.query(request)
        elif mode in ("hybrid", "exact", "vector"):
            response = await hybrid.query(request)
        else:
            response = await hippo.query(request)

        return {
            "query": query,
            "mode": mode,
            "matches": [
                {
                    "document_id": m.document_id,
                    "title": m.title,
                    "score": m.score,
                    "snippet": m.snippet,
                    "hop_count": m.hop_count,
                    "path": m.path,
                }
                for m in response.matches
            ],
            "associative_bridges": response.associative_bridges,
            "query_time_ms": response.query_time_ms,
        }

    # --------------------------------------------------------------------------
    # Tool 2: pkb_bridge_concept
    # --------------------------------------------------------------------------
    @mcp.tool()
    async def pkb_bridge_concept(
        target_concept: str,
        domain: str = "general",
    ) -> dict[str, Any]:
        """Surface candidate base domain concepts from prior notes for Structure-Mapping analogies.

        Args:
            target_concept: The novel concept to be learned or explained.
            domain: The target concept's domain (e.g. 'programming-ai', 'psychology-philosophy').

        Returns:
            Dict containing candidate base concepts, multi-hop associative bridges, and relevance rankings.
        """
        await _ensure_projections_ready()

        req = QueryRequest(
            query=target_concept,
            mode="associative",
            top_k=5,
        )
        response = await hippo.query(req)

        candidates = []
        for match in response.matches:
            candidates.append(
                {
                    "concept": match.title,
                    "document_id": match.document_id,
                    "score": match.score,
                    "hop_count": match.hop_count,
                    "path": match.path,
                    "snippet": match.snippet,
                }
            )

        return {
            "target_concept": target_concept,
            "target_domain": domain,
            "candidates": candidates,
            "associative_bridges": response.associative_bridges,
            "query_time_ms": response.query_time_ms,
        }

    # --------------------------------------------------------------------------
    # Tool 3: pkb_get_note
    # --------------------------------------------------------------------------
    @mcp.tool()
    async def pkb_get_note(path_or_title: str) -> dict[str, Any]:
        """Retrieve full note content, YAML frontmatter, tags/aliases, incoming backlinks, and outgoing wikilinks.

        Args:
            path_or_title: Note file path, stem name, title, or alias.

        Returns:
            Dict containing note metadata, full text content, and bidirectional graph links.
        """
        clean_target = path_or_title.strip()
        note_path: Optional[Path] = None

        cand_path = vault_dir / clean_target
        if cand_path.is_file():
            note_path = cand_path
        elif (vault_dir / f"{clean_target}.md").is_file():
            note_path = vault_dir / f"{clean_target}.md"
        else:
            target_lower = clean_target.lower()
            for root, dirs, files in os.walk(vault_dir):
                dirs[:] = [d for d in dirs if not d.startswith(".") and d != ".pkb"]
                for f in files:
                    if not f.endswith(".md"):
                        continue
                    p = Path(root) / f
                    try:
                        rel = p.relative_to(vault_dir).as_posix()
                    except ValueError:
                        rel = f

                    if (
                        rel.lower() == target_lower
                        or rel.lower() == f"{target_lower}.md"
                        or p.name.lower() == target_lower
                        or p.stem.lower() == target_lower
                        or p.stem.lower() == target_lower.removesuffix(".md")
                    ):
                        note_path = p
                        break

                    parsed = VaultParser.parse_file(p, vault_root=vault_dir)
                    if parsed.title.lower() == target_lower:
                        note_path = p
                        break
                    if any(a.lower() == target_lower for a in parsed.frontmatter.aliases):
                        note_path = p
                        break
                if note_path:
                    break

        if note_path is None or not note_path.exists():
            raise FileNotFoundError(f"Note '{path_or_title}' not found in vault: {vault_dir}")

        full_content = note_path.read_text(encoding="utf-8")
        doc = VaultParser.parse_file(note_path, vault_root=vault_dir)

        # Scan for incoming backlinks
        incoming_backlinks: list[str] = []
        self_doc_id = doc.id
        match_keys = {
            doc.title.lower(),
            note_path.stem.lower(),
            self_doc_id.lower(),
        }
        if self_doc_id.lower().endswith(".md"):
            match_keys.add(self_doc_id[:-3].lower())
        for a in doc.frontmatter.aliases:
            match_keys.add(a.lower())

        for root, dirs, files in os.walk(vault_dir):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d != ".pkb"]
            for f in files:
                if not f.endswith(".md"):
                    continue
                other_path = Path(root) / f
                if other_path.resolve() == note_path.resolve():
                    continue
                try:
                    other_doc = VaultParser.parse_file(other_path, vault_root=vault_dir)
                    if any(wl.lower() in match_keys for wl in other_doc.wikilinks):
                        if other_doc.id not in incoming_backlinks:
                            incoming_backlinks.append(other_doc.id)
                except Exception:
                    pass

        incoming_backlinks.sort()

        return {
            "id": doc.id,
            "path": doc.id,
            "title": doc.title,
            "domain": doc.domain,
            "tags": doc.frontmatter.tags,
            "aliases": doc.frontmatter.aliases,
            "frontmatter": doc.frontmatter.model_dump(),
            "content": full_content,
            "outgoing_wikilinks": doc.wikilinks,
            "incoming_backlinks": incoming_backlinks,
        }

    # --------------------------------------------------------------------------
    # Tool 4: pkb_create_scratchpad
    # --------------------------------------------------------------------------
    @mcp.tool()
    async def pkb_create_scratchpad(
        title: str,
        domain: str,
        hypothesis: str,
    ) -> str:
        """Create a structured pretest scratchpad in 20-scratchpad-pretests/ for Contrasting Case pretesting.

        Args:
            title: The concept or topic title.
            domain: Domain category ('programming-ai', 'psychology-philosophy', etc.).
            hypothesis: User's initial unassisted hypothesis or mental model.

        Returns:
            Relative file path of the created pretest scratchpad.
        """
        scratchpad_dir = vault_dir / "20-scratchpad-pretests"
        scratchpad_dir.mkdir(parents=True, exist_ok=True)

        today_str = date.today().strftime("%Y-%m-%d")
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
        if not slug:
            slug = "scratchpad"

        filename = f"{today_str}-{slug}.md"
        file_path = scratchpad_dir / filename

        content = (
            "---\n"
            f'title: "Pretest: {title}"\n'
            f"domain: {domain}\n"
            "tags:\n"
            "  - pretest\n"
            "  - contrasting-cases\n"
            "  - scratchpad\n"
            f"created_at: {time.time()}\n"
            "---\n\n"
            f"# Pretest Scratchpad: {title}\n\n"
            "## Initial Hypothesis & Mental Model\n"
            f"{hypothesis}\n\n"
            "## Contrasting Cases\n"
            "- **Case A (Baseline / Known Concept)**:\n"
            "- **Case B (Novel Behavior / Contradiction)**:\n\n"
            "## Predictions & Explanatory Mechanism\n"
            "<!-- Record your 3-5 sentence unassisted prediction before AI explanation -->\n"
        )

        file_path.write_text(content, encoding="utf-8")
        rel_path = f"20-scratchpad-pretests/{filename}"
        return rel_path

    # --------------------------------------------------------------------------
    # Tool 5: pkb_append_critique
    # --------------------------------------------------------------------------
    @mcp.tool()
    async def pkb_append_critique(
        note_path: str,
        critique: str,
    ) -> str:
        """Safely append a Socratic critique block to a note without modifying user text.

        Args:
            note_path: Relative path, filename, or title of the note in the vault.
            critique: The Socratic feedback, unstated co-premise audit, or missing link analysis.

        Returns:
            Confirmation status string.
        """
        cand = vault_dir / note_path
        target_path: Optional[Path] = None
        if cand.is_file():
            target_path = cand
        elif (vault_dir / f"{note_path}.md").is_file():
            target_path = vault_dir / f"{note_path}.md"
        else:
            target_lower = note_path.lower()
            for root, dirs, files in os.walk(vault_dir):
                dirs[:] = [d for d in dirs if not d.startswith(".") and d != ".pkb"]
                for f in files:
                    if not f.endswith(".md"):
                        continue
                    p = Path(root) / f
                    try:
                        rel = p.relative_to(vault_dir).as_posix()
                    except ValueError:
                        rel = f
                    if (
                        rel.lower() == target_lower
                        or rel.lower() == f"{target_lower}.md"
                        or p.name.lower() == target_lower
                        or p.stem.lower() == target_lower
                        or p.stem.lower() == target_lower.removesuffix(".md")
                    ):
                        target_path = p
                        break
                    try:
                        parsed = VaultParser.parse_file(p, vault_root=vault_dir)
                        if parsed.title.lower() == target_lower or any(
                            a.lower() == target_lower for a in parsed.frontmatter.aliases
                        ):
                            target_path = p
                            break
                    except Exception:
                        pass
                if target_path:
                    break

        if target_path is None or not target_path.exists():
            raise FileNotFoundError(f"Note '{note_path}' not found in vault")

        original = target_path.read_text(encoding="utf-8")
        updated = VaultParser.append_critique(original, critique)
        target_path.write_text(updated, encoding="utf-8")

        return f"Critique successfully appended to {target_path.name}"

    # --------------------------------------------------------------------------
    # Tool 6: pkb_lint_vault
    # --------------------------------------------------------------------------
    @mcp.tool()
    async def pkb_lint_vault() -> dict[str, Any]:
        """Run schema validation and broken link audit on all notes across the vault.

        Returns:
            Dict containing issue_count, total_issues, and list of LintIssue dicts.
        """
        issues = migration_engine.validate_vault()
        return {
            "issue_count": len(issues),
            "total_issues": len(issues),
            "issues": [issue.model_dump() for issue in issues],
        }

    # --------------------------------------------------------------------------
    # Tool 7: pkb_stage_flashcards
    # --------------------------------------------------------------------------
    @mcp.tool()
    async def pkb_stage_flashcards(
        source_note: str,
        cards: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Stage draft atomic flashcards to .pkb/staged_flashcards.json for human review.

        Args:
            source_note: Origin note path or title.
            cards: List of card dicts with 'front', 'back', and optional 'card_type'.

        Returns:
            Dict with staging status and card count.
        """
        staging_file = internal_dir / "staged_flashcards.json"
        existing: list[dict[str, Any]] = []
        if staging_file.exists():
            try:
                loaded = json.loads(staging_file.read_text(encoding="utf-8"))
                if isinstance(loaded, list):
                    existing = loaded
            except Exception:
                existing = []

        now = time.time()
        for i, c in enumerate(cards):
            card_id = c.get("id") or f"card-{int(now * 1000)}-{len(existing) + i}"
            entry = {
                "id": card_id,
                "front": c.get("front", ""),
                "back": c.get("back", ""),
                "card_type": c.get("card_type", "recognition"),
                "source_note": source_note,
                "status": "pending_review",
                "created_at": c.get("created_at", now),
            }
            existing.append(entry)

        staging_file.write_text(
            json.dumps(existing, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        return {
            "status": "pending_review",
            "staged_count": len(cards),
            "total_staged": len(existing),
            "source_note": source_note,
            "staged_file": str(staging_file),
        }

    # --------------------------------------------------------------------------
    # Tool 8: pkb_get_fsrs_due_words
    # --------------------------------------------------------------------------
    @mcp.tool()
    async def pkb_get_fsrs_due_words(
        deck_name: str = "Default",
        limit: int = 20,
    ) -> list[str]:
        """Query AnkiConnect for mature/due flashcard words for i+1 comprehensible input.

        Args:
            deck_name: The Anki deck name.
            limit: Maximum number of due words to return.

        Returns:
            List of due words/phrases, or graceful fallback notice if AnkiConnect is unavailable.
        """
        anki_url = "http://127.0.0.1:8765"
        payload = {
            "action": "findCards",
            "version": 6,
            "params": {"query": f'deck:"{deck_name}" is:due'},
        }
        try:
            req = urllib.request.Request(
                anki_url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=1.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                card_ids = data.get("result", [])
                if not card_ids:
                    return []

            info_payload = {
                "action": "cardsInfo",
                "version": 6,
                "params": {"cards": card_ids[:limit]},
            }
            info_req = urllib.request.Request(
                anki_url,
                data=json.dumps(info_payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(info_req, timeout=1.0) as resp:
                cards_info = json.loads(resp.read().decode("utf-8")).get("result", [])
                words: list[str] = []
                for card in cards_info:
                    fields = card.get("fields", {})
                    front = (
                        fields.get("Front", {}).get("value")
                        or fields.get("Text", {}).get("value")
                        or ""
                    )
                    clean_word = re.sub(r"<[^>]+>", "", front).strip()
                    if clean_word:
                        words.append(clean_word)
                return words
        except Exception:
            return [f"[AnkiConnect offline at {anki_url} - deck '{deck_name}' fallback]"]

    # Bind internal components and direct tool callables onto server instance
    mcp.config = config
    mcp.ledger = ledger
    mcp.projections = projections
    mcp.migration_engine = migration_engine

    mcp.pkb_search = pkb_search
    mcp.pkb_bridge_concept = pkb_bridge_concept
    mcp.pkb_get_note = pkb_get_note
    mcp.pkb_create_scratchpad = pkb_create_scratchpad
    mcp.pkb_append_critique = pkb_append_critique
    mcp.pkb_lint_vault = pkb_lint_vault
    mcp.pkb_stage_flashcards = pkb_stage_flashcards
    mcp.pkb_get_fsrs_due_words = pkb_get_fsrs_due_words

    mcp.tools = {
        "pkb_search": pkb_search,
        "pkb_bridge_concept": pkb_bridge_concept,
        "pkb_get_note": pkb_get_note,
        "pkb_create_scratchpad": pkb_create_scratchpad,
        "pkb_append_critique": pkb_append_critique,
        "pkb_lint_vault": pkb_lint_vault,
        "pkb_stage_flashcards": pkb_stage_flashcards,
        "pkb_get_fsrs_due_words": pkb_get_fsrs_due_words,
    }

    return mcp
