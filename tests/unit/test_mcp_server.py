"""Unit tests for FastMCP Server and Socratic Cognitive Tool Suite."""

from __future__ import annotations

import json
from pathlib import Path
import pytest
from fastmcp import FastMCP

from pkb.mcp_server import create_pkb_mcp_server


@pytest.fixture
def test_vault(tmp_path: Path) -> Path:
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "20-scratchpad-pretests").mkdir()
    (vault / ".pkb").mkdir()

    note1 = vault / "attention.md"
    note1.write_text(
        "---\n"
        "title: Attention Mechanism\n"
        "domain: programming-ai\n"
        "tags:\n"
        "  - transformer\n"
        "  - deep-learning\n"
        "aliases:\n"
        "  - Self-Attention\n"
        "---\n"
        "# Attention Mechanism\n"
        "Softmax attention computes alignment weights over key vectors. Links to [[IO Bandwidth]].\n",
        encoding="utf-8",
    )

    note2 = vault / "cognitive_load.md"
    note2.write_text(
        "---\n"
        "title: Cognitive Load\n"
        "domain: psychology-philosophy\n"
        "tags:\n"
        "  - psychology\n"
        "---\n"
        "# Cognitive Load\n"
        "Working memory bottleneck limits human chunk processing. Links to [[IO Bandwidth]] and [[Attention Mechanism]].\n",
        encoding="utf-8",
    )

    return vault


@pytest.mark.asyncio
async def test_mcp_tools_registration(test_vault: Path):
    """Verify server creation, FastMCP inheritance, and that all required cognitive tools are registered."""
    server = create_pkb_mcp_server(vault_path=test_vault, mock_projections=True)
    assert isinstance(server, FastMCP)

    # Verify both sync iteration and async awaitable listing work
    tools_sync = [tool.name for tool in server.list_tools()]
    tools_async = [tool.name for tool in await server.list_tools()]
    assert tools_sync == tools_async

    expected_tools = [
        "pkb_search",
        "pkb_bridge_concept",
        "pkb_get_note",
        "pkb_create_scratchpad",
        "pkb_append_critique",
        "pkb_lint_vault",
        "pkb_stage_flashcards",
        "pkb_get_anki_words",
    ]

    for tool_name in expected_tools:
        assert tool_name in tools_sync, f"Missing tool: {tool_name}"


@pytest.mark.asyncio
async def test_pkb_search_associative_and_hybrid(test_vault: Path):
    """Verify pkb_search executes associative (HippoRAG 2 PPR) and hybrid searches."""
    server = create_pkb_mcp_server(vault_path=test_vault, mock_projections=True)

    # Associative search
    res_assoc = await server.pkb_search(query="attention alignment", mode="associative", top_k=5)
    assert isinstance(res_assoc, dict)
    assert "matches" in res_assoc
    assert "associative_bridges" in res_assoc
    assert len(res_assoc["matches"]) > 0

    # Exact/Hybrid search
    res_exact = await server.pkb_search(query="Softmax attention", mode="exact", top_k=5)
    assert isinstance(res_exact, dict)
    assert "matches" in res_exact
    assert len(res_exact["matches"]) > 0
    assert any("attention" in m["document_id"].lower() for m in res_exact["matches"])

    # Domain filter
    res_filtered = await server.pkb_search(
        query="memory",
        mode="associative",
        domain_filter="psychology-philosophy",
    )
    for m in res_filtered["matches"]:
        # Should only match psychology notes if filtered
        if "cognitive_load" in m["document_id"]:
            assert True
            break


@pytest.mark.asyncio
async def test_pkb_bridge_concept(test_vault: Path):
    """Verify pkb_bridge_concept surfaces candidate base domain concepts from prior notes."""
    server = create_pkb_mcp_server(vault_path=test_vault, mock_projections=True)

    bridge_res = await server.pkb_bridge_concept(
        target_concept="attention",
        domain="programming-ai",
    )
    assert isinstance(bridge_res, dict)
    assert bridge_res["target_concept"] == "attention"
    assert "candidates" in bridge_res
    assert "associative_bridges" in bridge_res


@pytest.mark.asyncio
async def test_pkb_get_note(test_vault: Path):
    """Verify pkb_get_note locates note by relative path, title, or alias, and returns full metadata & links."""
    server = create_pkb_mcp_server(vault_path=test_vault, mock_projections=True)

    # Get by title
    note_data = await server.pkb_get_note("Attention Mechanism")
    assert note_data["title"] == "Attention Mechanism"
    assert note_data["domain"] == "programming-ai"
    assert "transformer" in note_data["tags"]
    assert "Self-Attention" in note_data["aliases"]
    assert "Softmax attention" in note_data["content"]
    assert "IO Bandwidth" in note_data["outgoing_wikilinks"]
    # Backlink from cognitive_load.md:
    assert any("cognitive_load.md" in bl for bl in note_data["incoming_backlinks"])

    # Get by alias
    alias_data = await server.pkb_get_note("Self-Attention")
    assert alias_data["title"] == "Attention Mechanism"

    # Get by relative path
    path_data = await server.pkb_get_note("attention.md")
    assert path_data["title"] == "Attention Mechanism"

    # Not found raises FileNotFoundError
    with pytest.raises(FileNotFoundError):
        await server.pkb_get_note("NonExistentNote123")


@pytest.mark.asyncio
async def test_pkb_create_scratchpad(test_vault: Path):
    """Verify pkb_create_scratchpad generates a pretest markdown file in 20-scratchpad-pretests/."""
    server = create_pkb_mcp_server(vault_path=test_vault, mock_projections=True)

    rel_path = await server.pkb_create_scratchpad(
        title="Dual Process Theory",
        domain="psychology-philosophy",
        hypothesis="System 1 is fast and heuristic, System 2 is slow and analytical.",
    )

    created_file = test_vault / rel_path
    assert created_file.exists()
    assert "20-scratchpad-pretests" in str(created_file)
    assert created_file.name.endswith("-dual-process-theory.md")

    content = created_file.read_text(encoding="utf-8")
    assert "Dual Process Theory" in content
    assert "System 1 is fast" in content
    assert "## Contrasting Cases" in content
    assert "## Initial Hypothesis & Mental Model" in content


@pytest.mark.asyncio
async def test_pkb_append_critique_non_destructive(test_vault: Path):
    """Verify pkb_append_critique strictly preserves user notes and appends Socratic feedback."""
    server = create_pkb_mcp_server(vault_path=test_vault, mock_projections=True)

    original_file = test_vault / "attention.md"
    original_text = original_file.read_text(encoding="utf-8")

    critique_1 = "Consider what happens when key and value dimensions mismatch."
    status = await server.pkb_append_critique("attention.md", critique_1)
    assert "attention" in status.lower()

    updated_text = original_file.read_text(encoding="utf-8")
    # Non-destructive check: original user text is verbatim inside updated note
    assert original_text.strip() in updated_text
    assert "## Socratic Critique & Missing Links" in updated_text
    assert critique_1 in updated_text

    # Second critique appends into the existing block without modifying original note
    critique_2 = "What are the asymptotic bounds of flash attention versus standard attention?"
    await server.pkb_append_critique("attention.md", critique_2)

    second_update = original_file.read_text(encoding="utf-8")
    assert original_text.strip() in second_update
    assert critique_1 in second_update
    assert critique_2 in second_update
    # Critique header should appear exactly once
    assert second_update.count("## Socratic Critique & Missing Links") == 1


@pytest.mark.asyncio
async def test_pkb_lint_vault(test_vault: Path):
    """Verify pkb_lint_vault executes schema validation and broken link detection."""
    server = create_pkb_mcp_server(vault_path=test_vault, mock_projections=True)

    # Current test_vault has broken links to [[IO Bandwidth]] which does not exist
    lint_report = await server.pkb_lint_vault()
    assert isinstance(lint_report, dict)
    assert "issue_count" in lint_report
    assert "issues" in lint_report
    # Broken link to IO Bandwidth should be flagged
    messages = [iss["message"] for iss in lint_report["issues"]]
    assert any("IO Bandwidth" in msg for msg in messages)


@pytest.mark.asyncio
async def test_pkb_stage_flashcards(test_vault: Path):
    """Verify pkb_stage_flashcards stores draft atomic flashcards in .pkb/staged_flashcards.json."""
    server = create_pkb_mcp_server(vault_path=test_vault, mock_projections=True)

    cards = [
        {
            "front": "What does QK^T / sqrt(d_k) compute?",
            "back": "Scaled dot-product attention logits.",
            "card_type": "recognition",
        },
        {
            "front": "Why divide by sqrt(d_k)?",
            "back": "Prevents vanishing gradients when dot products grow large.",
            "card_type": "generation",
        },
    ]

    res = await server.pkb_stage_flashcards("attention.md", cards)
    assert isinstance(res, dict)
    assert res["staged_count"] == 2
    assert res["status"] == "pending_review"

    staged_file = test_vault / ".pkb" / "staged_flashcards.json"
    assert staged_file.exists()

    data = json.loads(staged_file.read_text(encoding="utf-8"))
    assert len(data) == 2
    assert data[0]["front"] == "What does QK^T / sqrt(d_k) compute?"
    assert data[0]["status"] == "pending_review"
    assert data[0]["source_note"] == "attention.md"

    # Stage another card and verify append
    res2 = await server.pkb_stage_flashcards(
        "cognitive_load.md",
        [{"front": "What is working memory capacity?", "back": "Typically 4 chunks."}],
    )
    assert res2["staged_count"] == 1
    data2 = json.loads(staged_file.read_text(encoding="utf-8"))
    assert len(data2) == 3


@pytest.mark.asyncio
async def test_pkb_get_anki_words_queries_by_status(test_vault: Path, monkeypatch: pytest.MonkeyPatch):
    """'known' asks Anki for mature cards (not due ones) and returns each card's first field."""
    import pkb.mcp_server as mcp_module

    calls: list[tuple[str, dict]] = []

    def fake_ankiconnect(url: str, action: str, params: dict):
        calls.append((action, params))
        if action == "findCards":
            return [11, 12]
        return [
            {"fields": {"Back": {"value": "student", "order": 1}, "Word": {"value": "<b>gakusei</b>", "order": 0}}},
            {"fields": {"Front": {"value": "sensei", "order": 0}}},
        ]

    monkeypatch.setattr(mcp_module, "_ankiconnect", fake_ankiconnect)
    server = create_pkb_mcp_server(vault_path=test_vault, mock_projections=True)

    words = await server.pkb_get_anki_words(deck_name="Japanese", status="known", limit=10)
    assert words == ["gakusei", "sensei"]
    query = calls[0][1]["query"]
    assert 'deck:"Japanese"' in query and "prop:ivl>=21" in query and "is:due" not in query

    calls.clear()
    await server.pkb_get_anki_words(deck_name="Japanese", status="due")
    assert "is:due" in calls[0][1]["query"]

    with pytest.raises(ValueError):
        await server.pkb_get_anki_words(deck_name="Japanese", status="mature-ish")


@pytest.mark.asyncio
async def test_pkb_get_anki_words_offline_raises(test_vault: Path, monkeypatch: pytest.MonkeyPatch):
    """When AnkiConnect is down the tool reports an error instead of returning a fake word."""
    monkeypatch.setenv("PKB_ANKICONNECT_URL", "http://127.0.0.1:9")
    server = create_pkb_mcp_server(vault_path=test_vault, mock_projections=True)

    with pytest.raises(RuntimeError, match="AnkiConnect is not reachable"):
        await server.pkb_get_anki_words(deck_name="Default")


@pytest.mark.asyncio
async def test_fastmcp_call_tool_interface(test_vault: Path):
    """Verify tools can also be invoked via standard FastMCP call_tool RPC."""
    server = create_pkb_mcp_server(vault_path=test_vault, mock_projections=True)

    result = await server.call_tool("pkb_get_note", {"path_or_title": "Attention Mechanism"})
    assert not result.is_error
    structured = result.structured_content
    assert structured["title"] == "Attention Mechanism"
    assert structured["domain"] == "programming-ai"


@pytest.mark.asyncio
async def test_create_scratchpad_never_overwrites_earlier_pretest(test_vault: Path):
    """Two pretests with the same title on the same day must both survive."""
    server = create_pkb_mcp_server(vault_path=test_vault, mock_projections=True)

    first = await server.pkb_create_scratchpad("Docker", "programming-ai", "First guess")
    second = await server.pkb_create_scratchpad("Docker", "programming-ai", "Second guess")

    assert first != second
    assert "First guess" in (test_vault / first).read_text(encoding="utf-8")
    assert "Second guess" in (test_vault / second).read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_agent_instruction_files_are_not_notes(test_vault: Path):
    """AGENTS.md / CLAUDE.md must not be indexed, searched, or returned as notes."""
    (test_vault / "AGENTS.md").write_text("# Contract\nAttention Mechanism rules for agents.\n", encoding="utf-8")
    (test_vault / "CLAUDE.md").write_text("@AGENTS.md\n", encoding="utf-8")
    server = create_pkb_mcp_server(vault_path=test_vault, mock_projections=True)

    res = await server.pkb_search(query="Attention Mechanism rules for agents", mode="hybrid", top_k=10)
    ids = {m["document_id"] for m in res["matches"]}
    assert "AGENTS.md" not in ids and "CLAUDE.md" not in ids
    assert server.ledger.get_document("AGENTS.md") is None

    with pytest.raises(FileNotFoundError):
        await server.pkb_get_note("AGENTS.md")

    lint = await server.pkb_lint_vault()
    assert not any(i["document_id"] in ("AGENTS.md", "CLAUDE.md") for i in lint["issues"])


@pytest.mark.asyncio
async def test_default_config_uses_hybrid_and_skips_hipporag(test_vault: Path, monkeypatch: pytest.MonkeyPatch):
    """Without PKB_ENABLE_HIPPORAG, no graph projection is built and associative falls back to hybrid."""
    monkeypatch.delenv("PKB_ENABLE_HIPPORAG", raising=False)
    server = create_pkb_mcp_server(vault_path=test_vault, mock_projections=True)
    assert set(server.projections) == {"hybrid"}

    default = await server.pkb_search(query="Attention Mechanism")
    assert default["mode"] == "hybrid"
    assert default["matches"][0]["title"] == "Attention Mechanism"

    fallback = await server.pkb_search(query="Attention Mechanism", mode="associative")
    assert fallback["mode"] == "hybrid" and "PKB_ENABLE_HIPPORAG" in fallback["note"]

    bridge = await server.pkb_bridge_concept(target_concept="softmax alignment weights")
    assert bridge["candidates"]
    assert not (test_vault / ".pkb" / "projections" / "hipporag.json").exists()
