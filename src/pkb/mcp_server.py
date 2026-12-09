"""FastMCP Server & Socratic Cognitive Tool Suite for the AI-Native Personal Knowledge Base."""

from __future__ import annotations

from datetime import date
import json
from pathlib import Path
import re
import time
from typing import Any, Callable, Optional, Sequence
import urllib.error
import urllib.request

from fastmcp import FastMCP
from fastmcp.tools import Tool

from pkb.concept_tools import register_concept_tools
from pkb.history import History
from pkb.history_tools import register_history_tools
from pkb.language_tools import register_language_tools
from pkb.tidy import register_tidy_tools
from pkb.wrapup import register_wrapup_tools
from pkb.notes_tools import register_note_tools
from pkb.onboarding_tools import register_onboarding_tools
from pkb.review_tools import register_review_tools
from pkb.config import PKBConfig
from pkb.migration import MigrationEngine
from pkb.models import QueryRequest, QueryResponse
from pkb.parser import VaultParser
from pkb.projections.base import IProjectionEngine
from pkb.projections.registry import build_projections
from pkb.sync_ledger import SyncLedger
from pkb.concepts import CONCEPTS_DIR
from pkb.remote import ActorMiddleware
from pkb.vault import is_note_file, iter_note_files


# Sent to every client at connect: the vault's contract in brief, for agents that
# never read AGENTS.md (Cursor, Gemini CLI, Codex, a remote agent).
SERVER_INSTRUCTIONS = """This server is a learner's personal knowledge base. Its purpose is that the learner
understands, not that notes get written. The full contract is AGENTS.md in the vault.

Rules:
1. Never write your own explanation into a concept note: the learner explains every
   concept in their own words; drafting it is the learning. Guide them with questions in
   chat and save what they say with pkb_write_my_words (their words, read back, approved).
   Outside material goes only through pkb_scaffold, marked as not theirs.
2. No lecture before prediction. Before explaining something new, give two contrasting
   cases and ask for the learner's own prediction (pkb_create_scratchpad records it).
3. Help in tiers: a hint at the governing principle, then a strategy, then where the
   learner's reasoning breaks. Never jump to a full answer or full code.
4. Before teaching a concept, call pkb_get_concept and check its unknown prerequisites.
5. Every map change (pkb_upsert_concept, pkb_link, pkb_unlink, pkb_set_level) needs a
   reason a person will understand later: each change is one git commit naming you.
6. Levels go up through probes, not claims: one question answered from memory, graded
   honestly with pkb_record_review.
7. Don't suggest parked concepts. Offer next steps from pkb_frontier; never assign a path.
8. Never edit 10-raw-sources/ or 50-reviews/ files directly.

Levels: 1 "met" = taught or written about, not yet recalled on a later day; recall right
after learning stays at 1. Mark a concept met after teaching it (pkb_set_level 1, inferred).

Prompts: learn (a new concept), review (today's session), onboard (start an area),
bridge (connect two distant concepts), fill (write my notes with me), whats_else (what
exists beyond what I've learned).
"""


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
        tools = [c for c in self._local_provider._components.values() if isinstance(c, Tool)]
        return AwaitableList(tools)

    def get_tool(self, name: str, *args: Any, **kwargs: Any) -> Any:
        """Retrieve registered tool by name with dual sync attribute access and awaitable support."""
        for c in self._local_provider._components.values():
            if isinstance(c, Tool) and c.name == name:
                return AwaitableObject(c)
        raise KeyError(f"Tool not found: {name}")


# Anki search syntax for each word status offered by pkb_get_anki_words
ANKI_WORD_QUERIES: dict[str, str] = {
    "known": "prop:ivl>=21 -is:suspended",
    "due": "is:due -is:suspended",
    "learning": "is:learn -is:suspended",
}


def _ankiconnect(url: str, action: str, params: dict[str, Any]) -> Any:
    """Call one AnkiConnect action and return its result, raising on any failure."""
    payload = json.dumps({"action": action, "version": 6, "params": params}).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise RuntimeError(
            f"AnkiConnect is not reachable at {url}. Open Anki with the AnkiConnect add-on "
            f"installed, or set PKB_ANKICONNECT_URL. ({exc})"
        ) from exc
    if data.get("error"):
        raise RuntimeError(f"AnkiConnect {action} failed: {data['error']}")
    return data.get("result")


def create_pkb_mcp_server(
    vault_path: Path | None = None,
    mock_projections: bool = False,
    server_name: str = "pkb-server",
    auth: Any = None,
) -> PKBFastMCP:
    """Initialize FastMCP server exposing Socratic cognitive tools for Claude Code, Antigravity, and local LLMs.

    Args:
        vault_path: Path to the root Obsidian Markdown vault directory.
        mock_projections: Whether to use fast deterministic mock embeddings for testing.
        server_name: Name of the FastMCP server instance.
        auth: Optional FastMCP auth provider (bearer tokens for the HTTP transport).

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

    # Git history: one commit per tool change; edits made elsewhere are committed first.
    history = History(vault_dir, actor=config.actor, enabled=config.git_history)
    history.begin()
    projections_dir = internal_dir / "projections"
    projections_dir.mkdir(parents=True, exist_ok=True)

    # 1. Initialize Sync Ledger
    ledger_path = internal_dir / "sync_ledger.db"
    ledger = SyncLedger(ledger_path)

    # 2. Initialize Projections (hybrid always; HippoRAG only when enabled)
    projections = build_projections(config, projections_dir, mock=mock_projections)
    hybrid = projections["hybrid"]
    hippo = projections.get("hipporag")

    # 3. Initialize Migration & Rebuild Engine
    migration_engine = MigrationEngine(
        vault_root=vault_dir,
        ledger=ledger,
        projections=projections,
    )

    # 4. Instantiate FastMCP Server
    # Each tool call is credited to its caller in the history (token name or client name).
    mcp = PKBFastMCP(name=server_name, instructions=SERVER_INSTRUCTIONS, auth=auth,
                     middleware=[ActorMiddleware(use_client_name=config.actor == "agent")])

    _initialized = False

    async def _ensure_projections_ready() -> None:
        nonlocal _initialized
        if not _initialized:
            for proj in projections.values():
                await proj.init()
            _initialized = True
        await migration_engine.sync_all()

    # --------------------------------------------------------------------------
    # Tool 1: pkb_search
    # --------------------------------------------------------------------------
    @mcp.tool()
    async def pkb_search(
        query: str,
        mode: str = "hybrid",
        top_k: int = 5,
        domain_filter: Optional[str] = None,
    ) -> dict[str, Any]:
        """Search the PKB with hybrid (BM25 + vector), exact, vector, or associative retrieval.

        Args:
            query: The search query text.
            mode: 'hybrid' (default, BM25 + vectors fused with RRF), 'exact' (BM25), 'vector', or
                'associative' (experimental HippoRAG graph; falls back to hybrid unless
                PKB_ENABLE_HIPPORAG is set).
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

        note: Optional[str] = None
        if mode in ("hybrid", "exact", "vector"):
            response: QueryResponse = await hybrid.query(request)
        elif mode == "associative" and hippo is not None:
            response = await hippo.query(request)
        else:
            note = (
                f"Mode '{mode}' is not available (associative needs PKB_ENABLE_HIPPORAG=1); "
                "used hybrid instead."
            )
            mode = "hybrid"
            response = await hybrid.query(request.model_copy(update={"mode": "hybrid"}))

        result: dict[str, Any] = {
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
        if note:
            result["note"] = note
        return result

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

        if hippo is not None:
            response = await hippo.query(
                QueryRequest(query=target_concept, mode="associative", top_k=5)
            )
        else:
            response = await hybrid.query(
                QueryRequest(query=target_concept, mode="hybrid", top_k=5)
            )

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

    def _resolve_note(target: str) -> Path:
        """Find a note by relative path, file name, stem, title, or alias."""
        clean_target = target.strip()
        for cand in (vault_dir / clean_target, vault_dir / f"{clean_target}.md"):
            if cand.is_file() and is_note_file(cand.name):
                return cand

        target_lower = clean_target.lower()
        for p in iter_note_files(vault_dir):
            rel = p.relative_to(vault_dir).as_posix().lower()
            if (
                rel in (target_lower, f"{target_lower}.md")
                or p.name.lower() == target_lower
                or p.stem.lower() == target_lower.removesuffix(".md")
            ):
                return p
            try:
                parsed = VaultParser.parse_file(p, vault_root=vault_dir)
            except Exception:
                continue
            if parsed.title.lower() == target_lower or any(
                a.lower() == target_lower for a in parsed.frontmatter.aliases
            ):
                return p
        raise FileNotFoundError(f"Note '{target}' not found in vault: {vault_dir}")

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
        note_path = _resolve_note(path_or_title)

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

        for other_path in iter_note_files(vault_dir):
            if other_path.resolve() == note_path.resolve():
                continue
            try:
                other_doc = VaultParser.parse_file(other_path, vault_root=vault_dir)
            except Exception:
                continue
            if any(wl.lower() in match_keys for wl in other_doc.wikilinks):
                if other_doc.id not in incoming_backlinks:
                    incoming_backlinks.append(other_doc.id)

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

        # A pretest is the learner's own unassisted attempt: never overwrite one.
        filename = f"{today_str}-{slug}.md"
        file_path = scratchpad_dir / filename
        suffix = 2
        while file_path.exists():
            filename = f"{today_str}-{slug}-{suffix}.md"
            file_path = scratchpad_dir / filename
            suffix += 1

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

        history.begin()
        with open(file_path, "x", encoding="utf-8") as fh:
            fh.write(content)
        rel_path = f"20-scratchpad-pretests/{filename}"
        history.commit("scratchpad.create", f"create pretest {filename}", hypothesis[:200])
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
        target_path = _resolve_note(note_path)

        history.begin()
        original = target_path.read_text(encoding="utf-8")
        updated = VaultParser.append_critique(original, critique)
        target_path.write_text(updated, encoding="utf-8")
        concept = [target_path.stem] if target_path.parent.name == CONCEPTS_DIR else []
        history.commit("critique.append", f"append critique to {target_path.name}", critique[:200], concept)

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
    # Tool 8: pkb_get_anki_words
    # --------------------------------------------------------------------------
    @mcp.tool()
    async def pkb_get_anki_words(
        deck_name: str = "Default",
        status: str = "known",
        limit: int = 50,
    ) -> list[str]:
        """Fetch words from the learner's Anki deck through AnkiConnect.

        For i+1 comprehensible input, build passages from 'known' words (95-98% of the
        text) and introduce only a few new or 'due' ones.

        Args:
            deck_name: The Anki deck name.
            status: 'known' (mature: interval of 21+ days), 'due' (due for review today),
                or 'learning' (still in the learning steps).
            limit: Maximum number of words to return.

        Returns:
            The front field of each matching card, HTML stripped.

        Raises:
            ValueError: unknown status.
            RuntimeError: AnkiConnect is not reachable or returned an error.
        """
        if status not in ANKI_WORD_QUERIES:
            raise ValueError(f"status must be one of {sorted(ANKI_WORD_QUERIES)}, got '{status}'")
        anki_url = config.ankiconnect_url
        query = f'deck:"{deck_name}" {ANKI_WORD_QUERIES[status]}'

        card_ids = _ankiconnect(anki_url, "findCards", {"query": query})
        if not card_ids:
            return []
        cards_info = _ankiconnect(anki_url, "cardsInfo", {"cards": card_ids[:limit]})

        words: list[str] = []
        for card in cards_info:
            fields = card.get("fields", {})
            if not fields:
                continue
            first_field = min(fields.values(), key=lambda f: f.get("order", 0))
            word = re.sub(r"<[^>]+>", "", first_field.get("value", "")).strip()
            if word:
                words.append(word)
        return words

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
    mcp.pkb_get_anki_words = pkb_get_anki_words

    mcp.tools = {
        "pkb_search": pkb_search,
        "pkb_bridge_concept": pkb_bridge_concept,
        "pkb_get_note": pkb_get_note,
        "pkb_create_scratchpad": pkb_create_scratchpad,
        "pkb_append_critique": pkb_append_critique,
        "pkb_lint_vault": pkb_lint_vault,
        "pkb_stage_flashcards": pkb_stage_flashcards,
        "pkb_get_anki_words": pkb_get_anki_words,
    }

    # Concept map tools (frontmatter-only writes)
    review_tools = register_review_tools(
        mcp, vault_dir, daily_minutes=config.review_daily_minutes,
        embed=getattr(hybrid, "_embed", None), history=history,
    )
    tool_sets = {**register_concept_tools(mcp, vault_dir, history), **review_tools,
                 **register_onboarding_tools(mcp, vault_dir, history),
                 **register_history_tools(mcp, vault_dir, history),
                 **register_language_tools(mcp, vault_dir, internal_dir, history),
                 **register_tidy_tools(mcp, vault_dir, history),
                 **register_wrapup_tools(mcp, vault_dir, history),
                 **register_note_tools(mcp, vault_dir, history)}
    for name, fn in tool_sets.items():
        setattr(mcp, name, fn)
        mcp.tools[name] = fn

    register_prompts(mcp)
    return mcp


def register_prompts(mcp: FastMCP) -> None:
    """Slash-command style starting points, for agents without the vault's skills."""

    @mcp.prompt(name="learn", description="Learn a new concept: pretest first, then tiered help.")
    def learn(concept: str) -> str:
        return (
            f"I want to learn {concept}.\n\n"
            f"1. Call pkb_get_concept('{concept}'). If it doesn't exist, offer to add it as a stub "
            "with pkb_upsert_concept (create_missing=true) and a reason. If prerequisites_not_yet_known "
            "is not empty, check each with one quick question first, and offer (don't force) to cover a gap.\n"
            "2. Search my notes (pkb_search, pkb_bridge_concept) for something I already know that works "
            "the same way.\n"
            "3. Before explaining anything, give me two contrasting cases that differ in one way and ask me "
            "to predict what happens and why. Record my prediction with pkb_create_scratchpad.\n"
            "4. Then help only in tiers: the governing principle, then a strategy, then where my reasoning "
            "breaks. No full answers or code until I've tried each tier.\n"
            "5. At the end, mark it met (pkb_set_level 1, inferred) if it was at 0. Then fill the note with me: "
            "ask for 'In my words' and 'Mechanism' one at a time, let me answer in chat, read my words back, "
            "and save them with pkb_write_my_words once I agree. Don't supply the content; hint in tiers if I'm "
            "stuck. Don't test me on it today for level 2: tomorrow's recall is the real test."
        )

    @mcp.prompt(name="review", description="Run today's review session within the daily budget.")
    def review(minutes: str = "") -> str:
        budget = f"pkb_review_session(minutes={minutes})" if minutes.strip() else "pkb_review_session()"
        return (
            f"Run my review session. Call {budget} and follow its how_to_run.\n"
            "For each item: write one probe from its probe_guide, show me nothing first, ask how sure I am, "
            "then grade honestly (again, hard, good, easy) with pkb_record_review and my answer verbatim. "
            "If I disagree with a grade, use pkb_override_review. For a bridge item, ask how the two concepts "
            "share a mechanism and where the analogy breaks, then pkb_record_bridge. Stop at the budget "
            "unless I ask for more."
        )

    @mcp.prompt(name="onboard", description="Start an area: map it, place me adaptively, suggest a frontier.")
    def onboard(area: str) -> str:
        return (
            f"I'm starting on {area}.\n"
            "1. If the area isn't mapped, lay it out with pkb_map_area as stubs; keep `requires` honest "
            "(can't use this without that). Ask me what it builds on from outside itself and pass those as "
            "foundations. Show me the map and let me correct it.\n"
            "2. Place me: loop pkb_placement_next, ask its question, record my answer with "
            "pkb_placement_claim. When a claim returns check_now, ask one probe and record it with "
            "pkb_record_review.\n"
            "3. Finish with pkb_frontier (what I'm ready for, goals first) and pkb_find_gaps. Offer options; "
            "don't assign a path."
        )

    @mcp.prompt(name="fill", description="Fill in my concept notes with me, in my words, in chat.")
    def fill(concept: str = "") -> str:
        start = (f"Start with {concept}: pkb_get_concept('{concept}')." if concept.strip() else
                 "Find notes I've met but not written up: pkb_concept_map, then pkb_get_concept on "
                 "concepts at level 1 or more whose empty_sections include 'In my words'. Offer me three.")
        return (
            f"Help me fill in my notes without opening Obsidian. {start}\n"
            "For each empty section, one at a time: ask a question that makes me produce it (In my words: "
            "what is it and what problem does it solve? Mechanism: how does it work underneath, in one "
            "sentence with no jargon? Where I've used it: when did you meet it? Open questions: what's "
            "still unclear?). Let me answer. If I'm stuck, hint in tiers; never give me the answer to copy. "
            "Point out a gap or error with a question, and let me fix it. Then read my words back (typos "
            "fixed, my phrasing kept) and save them with pkb_write_my_words(learner_confirmed=true) once I "
            "agree. Skip any section I want to skip."
        )

    @mcp.prompt(name="whats_else", description="Show me what exists beyond what I've learned, marked as outside material.")
    def whats_else(concept: str) -> str:
        return (
            f"I've learned {concept}, but I don't want to think it's all there is.\n"
            f"1. pkb_get_concept('{concept}'): look at same_area and links.\n"
            "2. Tell me briefly what else exists alongside it (other members of the family, the usual "
            "alternative, the prerequisite I skipped) - a short list, one line each, with a source if you "
            "have one. Ask which I want added.\n"
            "3. Add the chosen ones with pkb_scaffold (relation sibling, area, contrasts, related or "
            "prerequisite). They're marked as outside material, level 0. Don't teach them now, and don't "
            "write in my sections. Show me the coverage it returns."
        )

    @mcp.prompt(name="bridge", description="Connect a concept to something distant that works the same way.")
    def bridge(concept: str = "") -> str:
        start = (f"Start from {concept}: find a distant concept in my notes with pkb_bridge_concept."
                 if concept.strip() else "Pick a bridge from pkb_review_session (its bridge item).")
        return (
            f"{start}\nAsk me how the two share a mechanism and where the analogy breaks. Don't answer "
            "for me. Record what I said with pkb_record_bridge; if it holds, offer to link them as "
            "`related` with pkb_link and a reason."
        )
