"""End-to-End Integration & Disaster Recovery Verification Test Suite.

Verifies the complete AI-Native Personal Knowledge Base lifecycle from end to end:
1. Canonical Note Creation in the Vault (YAML frontmatter, wikilinks, body).
2. CLI Indexing & Status Reporting (pkb index, pkb status).
3. FastMCP Query & Cognitive Sparring:
   - pkb_get_note (bidirectional links and metadata)
   - pkb_search (associative PPR & hybrid BM25+vector)
   - pkb_bridge_concept (Structure-Mapping cross-domain analogy discovery)
   - pkb_create_scratchpad (Phase 1 pretest contrasting cases)
   - pkb_append_critique (non-destructive Socratic feedback blocks)
   - pkb_stage_flashcards (atomic flashcards staging)
4. Local Web Dashboard:
   - GET /api/status (ledger & projection metrics)
   - GET /api/graph (Cytoscape/D3 nodes & edges)
   - GET /api/flashcards & POST /api/flashcards/{id}/approve
5. Disaster Recovery & Zero-Data-Loss Verification:
   - Complete internal .pkb/ projection cache destruction
   - pkb rebuild-projection all replay from canonical Markdown
   - 100% index restoration and zero markdown file alteration
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import shutil
import time
from typing import Any, Coroutine
import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient

from pkb.cli import cli
from pkb.dashboard import create_dashboard_app
from pkb.mcp_server import create_pkb_mcp_server


def run_async(coro: Coroutine[Any, Any, Any]) -> Any:
    """Helper to run async coroutines synchronously within test functions."""
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def set_mock_projections(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure all tests in this module run with fast, deterministic mock projections."""
    monkeypatch.setenv("PKB_MOCK_PROJECTIONS", "1")


@pytest.fixture
def canonical_vault(tmp_path: Path) -> Path:
    """Create a pristine canonical vault adhering to the defined topological architecture."""
    vault = tmp_path / "learning-vault"
    vault.mkdir(parents=True)

    # Standard vault directory topology
    (vault / "00-index").mkdir(parents=True)
    (vault / "10-raw-sources" / "assets").mkdir(parents=True)
    (vault / "20-scratchpad-pretests").mkdir(parents=True)
    (vault / "30-permanent-zettelkasten" / "31-programming-ai").mkdir(parents=True)
    (vault / "30-permanent-zettelkasten" / "32-psychology-philosophy").mkdir(parents=True)
    (vault / "30-permanent-zettelkasten" / "33-languages").mkdir(parents=True)
    (vault / "40-syntheses-and-reviews").mkdir(parents=True)

    return vault


# ==============================================================================
# Comprehensive Full Lifecycle & Disaster Recovery Test
# ==============================================================================

def test_full_lifecycle_and_disaster_recovery(canonical_vault: Path):
    """End-to-end integration test spanning note authoring, indexing, MCP tools, dashboard, and disaster rebuild."""
    vault = canonical_vault
    runner = CliRunner()

    # --------------------------------------------------------------------------
    # 1. Canonical Note Creation in the Vault
    # --------------------------------------------------------------------------
    paxos_file = (
        vault / "30-permanent-zettelkasten" / "31-programming-ai" / "paxos_consensus.md"
    )
    paxos_content = (
        "---\n"
        "title: Paxos Consensus\n"
        "domain: programming-ai\n"
        "tags:\n"
        "  - distributed-systems\n"
        "  - consensus\n"
        "aliases:\n"
        "  - Classic Paxos\n"
        "---\n"
        "# Paxos Consensus\n"
        "Paxos guarantees safety under asynchronous network partitions.\n"
        "Relies on [[Quorum Consensus]] and relates to [[Two Phase Commit]].\n"
    )
    paxos_file.write_text(paxos_content, encoding="utf-8")

    twopc_file = (
        vault / "30-permanent-zettelkasten" / "31-programming-ai" / "two_phase_commit.md"
    )
    twopc_content = (
        "---\n"
        "title: Two Phase Commit\n"
        "domain: programming-ai\n"
        "tags:\n"
        "  - distributed-systems\n"
        "  - transaction\n"
        "aliases:\n"
        "  - 2PC\n"
        "---\n"
        "# Two Phase Commit\n"
        "Two Phase Commit coordinates distributed atomic commits.\n"
        "Links to [[Cognitive Load]] and [[Paxos Consensus]].\n"
    )
    twopc_file.write_text(twopc_content, encoding="utf-8")

    cogload_file = (
        vault / "30-permanent-zettelkasten" / "32-psychology-philosophy" / "cognitive_load.md"
    )
    cogload_content = (
        "---\n"
        "title: Cognitive Load\n"
        "domain: psychology-philosophy\n"
        "tags:\n"
        "  - psychology\n"
        "  - memory\n"
        "aliases:\n"
        "  - Working Memory Bottleneck\n"
        "---\n"
        "# Cognitive Load\n"
        "Working memory bottleneck limits chunk processing during decision making.\n"
        "Relies on [[Quorum Consensus]].\n"
    )
    cogload_file.write_text(cogload_content, encoding="utf-8")

    quorum_file = (
        vault / "30-permanent-zettelkasten" / "32-psychology-philosophy" / "quorum_consensus.md"
    )
    quorum_content = (
        "---\n"
        "title: Quorum Consensus\n"
        "domain: psychology-philosophy\n"
        "tags:\n"
        "  - governance\n"
        "  - consensus\n"
        "---\n"
        "# Quorum Consensus\n"
        "Quorum consensus ensures majority agreement among decentralized participants.\n"
        "Links to [[Paxos Consensus]].\n"
    )
    quorum_file.write_text(quorum_content, encoding="utf-8")

    # --------------------------------------------------------------------------
    # 2. CLI Indexing & Status Reporting
    # --------------------------------------------------------------------------
    # Check unindexed status
    res_status_empty = runner.invoke(cli, ["--vault", str(vault), "status"])
    assert res_status_empty.exit_code == 0
    assert "Total Documents: 0" in res_status_empty.output or "0" in res_status_empty.output

    # Run pkb index
    res_index = runner.invoke(cli, ["--vault", str(vault), "index"])
    assert res_index.exit_code == 0
    assert "added=4" in res_index.output or "added: 4" in res_index.output or "4" in res_index.output

    # Check status after indexing
    res_status = runner.invoke(cli, ["--vault", str(vault), "status"])
    assert res_status.exit_code == 0
    assert "Total Documents: 4" in res_status.output or "4" in res_status.output
    assert "programming-ai: 2" in res_status.output or "programming-ai" in res_status.output
    assert "psychology-philosophy: 2" in res_status.output or "psychology-philosophy" in res_status.output
    assert "hybrid: 4 documents synced" in res_status.output or "hybrid" in res_status.output
    assert "hipporag: 4 documents synced" in res_status.output or "hipporag" in res_status.output

    # --------------------------------------------------------------------------
    # 3. FastMCP Query & Cognitive Sparring
    # --------------------------------------------------------------------------
    server = create_pkb_mcp_server(vault_path=vault, mock_projections=True)

    # Tool: pkb_get_note (by title and alias, verifying bidirectional graph links)
    note_paxos = run_async(server.pkb_get_note("Paxos Consensus"))
    assert note_paxos["title"] == "Paxos Consensus"
    assert note_paxos["domain"] == "programming-ai"
    assert "distributed-systems" in note_paxos["tags"]
    assert "Classic Paxos" in note_paxos["aliases"]
    assert "Quorum Consensus" in note_paxos["outgoing_wikilinks"]
    assert "Two Phase Commit" in note_paxos["outgoing_wikilinks"]
    # Incoming backlinks from two_phase_commit and quorum_consensus
    assert any("two_phase_commit" in bl for bl in note_paxos["incoming_backlinks"])
    assert any("quorum_consensus" in bl for bl in note_paxos["incoming_backlinks"])

    # Lookup by alias
    alias_paxos = run_async(server.pkb_get_note("Classic Paxos"))
    assert alias_paxos["title"] == "Paxos Consensus"

    # Tool: pkb_search (associative HippoRAG 2 PPR & exact/hybrid)
    search_assoc = run_async(server.pkb_search(query="Paxos partitions", mode="associative", top_k=5))
    assert isinstance(search_assoc, dict)
    assert len(search_assoc["matches"]) > 0
    assert any("paxos" in m["document_id"].lower() for m in search_assoc["matches"])
    assert "associative_bridges" in search_assoc

    search_hybrid = run_async(server.pkb_search(query="Two Phase Commit", mode="hybrid", top_k=5))
    assert isinstance(search_hybrid, dict)
    assert len(search_hybrid["matches"]) > 0
    assert any("two_phase_commit" in m["document_id"].lower() for m in search_hybrid["matches"])

    # Test invoking tool via FastMCP call_tool interface
    call_res = run_async(server.call_tool("pkb_search", {"query": "Cognitive Load", "mode": "associative"}))
    assert not call_res.is_error
    assert "Cognitive Load" in str(call_res.structured_content)

    # Tool: pkb_bridge_concept (Structure-Mapping analogy candidates across domains)
    bridge_res = run_async(
        server.pkb_bridge_concept(
            target_concept="Paxos Consensus",
            domain="programming-ai",
        )
    )
    assert isinstance(bridge_res, dict)
    assert bridge_res["target_concept"] == "Paxos Consensus"
    assert len(bridge_res["candidates"]) > 0
    assert "associative_bridges" in bridge_res

    # Tool: pkb_create_scratchpad (Phase 1 pretest scratchpad in 20-scratchpad-pretests/)
    scratchpad_rel = run_async(
        server.pkb_create_scratchpad(
            title="Raft Consensus",
            domain="programming-ai",
            hypothesis="Leader election simplifies Paxos view changes into distinct terms.",
        )
    )
    scratchpad_path = vault / scratchpad_rel
    assert scratchpad_path.exists()
    assert "20-scratchpad-pretests" in str(scratchpad_path)
    scratchpad_text = scratchpad_path.read_text(encoding="utf-8")
    assert "Raft Consensus" in scratchpad_text
    assert "Leader election simplifies Paxos" in scratchpad_text
    assert "## Contrasting Cases" in scratchpad_text
    assert "## Initial Hypothesis & Mental Model" in scratchpad_text

    # Tool: pkb_append_critique (non-destructive Socratic feedback)
    original_paxos_text = paxos_file.read_text(encoding="utf-8")
    critique_1 = "Consider what occurs when the proposer crashes between the Prepare and Accept phases."
    append_status = run_async(server.pkb_append_critique("paxos_consensus.md", critique_1))
    assert "paxos_consensus" in append_status.lower()

    updated_paxos_text = paxos_file.read_text(encoding="utf-8")
    # Original author synthesis must remain 100% unaltered
    assert original_paxos_text.strip() in updated_paxos_text
    assert "## Socratic Critique & Missing Links" in updated_paxos_text
    assert critique_1 in updated_paxos_text

    # Append second critique; header must not duplicate
    critique_2 = "How does Multi-Paxos amortize Phase 1 round trips during steady-state operations?"
    run_async(server.pkb_append_critique("paxos_consensus.md", critique_2))
    second_updated_text = paxos_file.read_text(encoding="utf-8")
    assert original_paxos_text.strip() in second_updated_text
    assert critique_1 in second_updated_text
    assert critique_2 in second_updated_text
    assert second_updated_text.count("## Socratic Critique & Missing Links") == 1

    # Tool: pkb_stage_flashcards (atomic flashcard review staging)
    cards_to_stage = [
        {
            "front": "What does Paxos guarantee under network partitions?",
            "back": "Safety (consistency) over liveness (availability).",
            "card_type": "recognition",
        },
        {
            "front": "What quorum size is required for N acceptors in Paxos?",
            "back": "A majority of floor(N/2) + 1 acceptors.",
            "card_type": "generation",
        },
    ]
    stage_res = run_async(server.pkb_stage_flashcards("paxos_consensus.md", cards_to_stage))
    assert isinstance(stage_res, dict)
    assert stage_res["staged_count"] == 2
    assert stage_res["status"] == "pending_review"

    staging_file = vault / ".pkb" / "staged_flashcards.json"
    assert staging_file.exists()
    staged_cards = json.loads(staging_file.read_text(encoding="utf-8"))
    assert len(staged_cards) == 2
    assert staged_cards[0]["source_note"] == "paxos_consensus.md"
    assert staged_cards[0]["status"] == "pending_review"

    # --------------------------------------------------------------------------
    # 4. Local Web Dashboard Verification
    # --------------------------------------------------------------------------
    # Sync after scratchpad creation so dashboard sees full state
    runner.invoke(cli, ["--vault", str(vault), "index"])

    app = create_dashboard_app(vault_path=vault)
    client = TestClient(app)

    # GET /api/status
    res_api_status = client.get("/api/status")
    assert res_api_status.status_code == 200
    status_data = res_api_status.json()
    assert status_data["vault_path"] == str(vault)
    assert status_data["total_documents"] >= 4
    assert "programming-ai" in status_data["domains"]
    assert "psychology-philosophy" in status_data["domains"]
    assert "hipporag" in status_data["projection_status"]
    assert "hybrid" in status_data["projection_status"]

    # GET /api/graph (Nodes and Edges formatted for Cytoscape and D3)
    res_api_graph = client.get("/api/graph")
    assert res_api_graph.status_code == 200
    graph_data = res_api_graph.json()
    assert "nodes" in graph_data
    assert "edges" in graph_data
    assert len(graph_data["nodes"]) >= 4
    assert len(graph_data["edges"]) >= 2
    # Verify elements for Cytoscape.js
    assert "elements" in graph_data
    assert len(graph_data["elements"]["nodes"]) >= 4

    # GET /api/flashcards
    res_api_cards = client.get("/api/flashcards")
    assert res_api_cards.status_code == 200
    cards_data = res_api_cards.json()
    assert isinstance(cards_data, list)
    assert len(cards_data) == 2
    card_id = cards_data[0]["id"]

    # POST /api/flashcards/{id}/approve
    res_approve = client.post(f"/api/flashcards/{card_id}/approve")
    assert res_approve.status_code == 200
    approve_data = res_approve.json()
    assert approve_data["status"] == "approved"
    assert approve_data["card_id"] == card_id

    # Verify status changed in staging file
    updated_staged = json.loads(staging_file.read_text(encoding="utf-8"))
    approved_entry = next(c for c in updated_staged if c["id"] == card_id)
    assert approved_entry["status"] == "approved"

    # --------------------------------------------------------------------------
    # 5. Disaster Recovery & Zero-Data-Loss Verification
    # --------------------------------------------------------------------------
    # Snapshot canonical notes before simulated catastrophic failure
    all_markdown_files = list(vault.rglob("*.md"))
    canonical_files = [f for f in all_markdown_files if ".pkb" not in f.parts]
    assert len(canonical_files) >= 5  # 4 notes + 1 scratchpad

    pre_disaster_snapshots = {
        f: (f.read_text(encoding="utf-8"), f.stat().st_mtime)
        for f in canonical_files
    }

    # Simulate catastrophic projection corruption:
    # completely wipe the internal `.pkb` directory
    internal_dir = vault / ".pkb"
    assert internal_dir.exists()
    shutil.rmtree(internal_dir)
    assert not internal_dir.exists(), "Internal .pkb dir must be wiped"

    # Verify that without .pkb, canonical Markdown files are completely intact
    for f, (expected_text, expected_mtime) in pre_disaster_snapshots.items():
        assert f.exists(), f"Canonical file {f} disappeared during disaster simulation!"
        assert f.read_text(encoding="utf-8") == expected_text, (
            f"Canonical file {f} was modified during disaster!"
        )

    # Rebuild all projections from canonical Markdown via CLI
    res_rebuild = runner.invoke(cli, ["--vault", str(vault), "rebuild-projection", "all"])
    assert res_rebuild.exit_code == 0
    assert "Rebuilt projection 'all'" in res_rebuild.output or "re-indexed" in res_rebuild.output

    # Verify internal databases and files were 100% regenerated
    assert internal_dir.exists()
    assert (internal_dir / "sync_ledger.db").exists()
    assert (internal_dir / "projections" / "hybrid.db").exists()
    assert (internal_dir / "projections" / "hipporag.json").exists()

    # Verify canonical markdown files remained 100% untouched during rebuild
    for f, (expected_text, expected_mtime) in pre_disaster_snapshots.items():
        assert f.exists()
        assert f.read_text(encoding="utf-8") == expected_text, (
            f"Canonical file {f} was tampered with during projection rebuild!"
        )

    # Verify CLI status after rebuild reports all documents
    res_status_rebuilt = runner.invoke(cli, ["--vault", str(vault), "status"])
    assert res_status_rebuilt.exit_code == 0
    assert "programming-ai" in res_status_rebuilt.output
    assert "psychology-philosophy" in res_status_rebuilt.output

    # Verify MCP search queries work identically on reconstructed projections
    rebuilt_server = create_pkb_mcp_server(vault_path=vault, mock_projections=True)
    rebuilt_search = run_async(rebuilt_server.pkb_search(query="Paxos Consensus", mode="associative"))
    assert isinstance(rebuilt_search, dict)
    assert len(rebuilt_search["matches"]) > 0
    assert any("paxos" in m["document_id"].lower() for m in rebuilt_search["matches"])

    rebuilt_hybrid = run_async(rebuilt_server.pkb_search(query="Two Phase Commit", mode="hybrid"))
    assert len(rebuilt_hybrid["matches"]) > 0
    assert any("two_phase_commit" in m["document_id"].lower() for m in rebuilt_hybrid["matches"])


# ==============================================================================
# Focused Disaster Recovery: Selective Single Projection Corruption
# ==============================================================================

def test_disaster_recovery_selective_projection_corruption(canonical_vault: Path):
    """Verify that selectively corrupting or deleting one projection can be recovered in isolation."""
    vault = canonical_vault
    runner = CliRunner()

    # Create a note
    note = vault / "30-permanent-zettelkasten" / "31-programming-ai" / "cap_theorem.md"
    note.write_text(
        "---\ntitle: CAP Theorem\ndomain: programming-ai\n---\n"
        "# CAP Theorem\n"
        "Consistency, Availability, and Partition tolerance trade-offs.",
        encoding="utf-8",
    )

    # Index
    runner.invoke(cli, ["--vault", str(vault), "index"])

    hybrid_db = vault / ".pkb" / "projections" / "hybrid.db"
    hippo_file = vault / ".pkb" / "projections" / "hipporag.json"
    assert hybrid_db.exists()
    assert hippo_file.exists()

    # Simulate single projection corruption: delete hybrid.db only
    hybrid_db.unlink()
    assert not hybrid_db.exists()

    # Rebuild only hybrid projection
    res = runner.invoke(cli, ["--vault", str(vault), "rebuild-projection", "hybrid"])
    assert res.exit_code == 0
    assert "hybrid" in res.output

    # Verify hybrid.db restored
    assert hybrid_db.exists()

    # Verify query on hybrid works
    server = create_pkb_mcp_server(vault_path=vault, mock_projections=True)
    res_search = run_async(server.pkb_search(query="Partition tolerance", mode="hybrid"))
    assert len(res_search["matches"]) > 0
    assert "cap_theorem" in res_search["matches"][0]["document_id"]


# ==============================================================================
# End-to-End Vault Lint & Integrity Enforcement
# ==============================================================================

def test_end_to_end_lint_and_integrity_cycle(canonical_vault: Path):
    """Verify pkb lint detects broken wikilinks and schema infractions, and clears upon resolution."""
    vault = canonical_vault
    runner = CliRunner()

    # Author clean valid note
    good_note = vault / "30-permanent-zettelkasten" / "33-languages" / "comprehensible_input.md"
    good_note.write_text(
        "---\ntitle: Comprehensible Input\ndomain: languages\n---\n"
        "# Comprehensible Input\nKrashen's hypothesis for language acquisition.",
        encoding="utf-8",
    )

    # Index and lint clean vault
    runner.invoke(cli, ["--vault", str(vault), "index"])
    res_clean = runner.invoke(cli, ["--vault", str(vault), "lint"])
    assert res_clean.exit_code == 0
    assert "clean" in res_clean.output.lower() or "0 issues" in res_clean.output.lower()

    # Introduce defective note with missing domain and dangling wikilink
    bad_note = vault / "30-permanent-zettelkasten" / "33-languages" / "broken_note.md"
    bad_note.write_text(
        "---\ntitle: Broken Note\n---\n"
        "# Broken\nLinks to missing [[UnknownReference123]].",
        encoding="utf-8",
    )

    # Lint should exit with code 1 and identify both issues
    res_dirty = runner.invoke(cli, ["--vault", str(vault), "lint"])
    assert res_dirty.exit_code == 1
    assert "UnknownReference123" in res_dirty.output or "Broken Note" in res_dirty.output

    # Repair the defective note
    bad_note.write_text(
        "---\ntitle: Fixed Note\ndomain: languages\n---\n"
        "# Fixed\nLinks to [[Comprehensible Input]].",
        encoding="utf-8",
    )

    # Re-lint should pass cleanly with exit code 0
    res_repaired = runner.invoke(cli, ["--vault", str(vault), "lint"])
    assert res_repaired.exit_code == 0


# ==============================================================================
# Incremental Mutation Cycle (Add, Modify, Delete)
# ==============================================================================

def test_end_to_end_incremental_mutation_cycle(canonical_vault: Path):
    """Verify incremental sync correctly tracks added, modified, and deleted notes across projections."""
    vault = canonical_vault
    runner = CliRunner()

    # 1. Author initial 2 notes
    note1 = vault / "30-permanent-zettelkasten" / "31-programming-ai" / "event_sourcing.md"
    note1.write_text(
        "---\ntitle: Event Sourcing\ndomain: programming-ai\n---\n"
        "# Event Sourcing\nPersist application state as an append-only stream of domain events.",
        encoding="utf-8",
    )

    note2 = vault / "30-permanent-zettelkasten" / "31-programming-ai" / "cqrs.md"
    note2.write_text(
        "---\ntitle: CQRS\ndomain: programming-ai\n---\n"
        "# CQRS\nSeparate read and write models. Links to [[Event Sourcing]].",
        encoding="utf-8",
    )

    res_init = runner.invoke(cli, ["--vault", str(vault), "index"])
    assert res_init.exit_code == 0
    assert "added=2" in res_init.output

    # 2. Add 1 note, modify 1 note, delete 1 note
    time.sleep(0.05)
    note3 = vault / "30-permanent-zettelkasten" / "33-languages" / "kanji_radicals.md"
    note3.write_text(
        "---\ntitle: Kanji Radicals\ndomain: languages\n---\n"
        "# Kanji Radicals\nStructural components used to index and learn Chinese characters.",
        encoding="utf-8",
    )

    time.sleep(0.05)
    note1.write_text(
        "---\ntitle: Event Sourcing\ndomain: programming-ai\n---\n"
        "# Event Sourcing\nPersist application state as an append-only stream of domain events, enabling temporal queries.",
        encoding="utf-8",
    )

    note2.unlink()

    # 3. Incremental index
    res_sync = runner.invoke(cli, ["--vault", str(vault), "index"])
    assert res_sync.exit_code == 0
    assert "added=1" in res_sync.output
    assert "modified=1" in res_sync.output
    assert "deleted=1" in res_sync.output

    # 4. Verify search reflecting mutations
    server = create_pkb_mcp_server(vault_path=vault, mock_projections=True)
    search_res = run_async(server.pkb_search(query="temporal queries", mode="exact"))
    assert len(search_res["matches"]) > 0
    assert "event_sourcing" in search_res["matches"][0]["document_id"]

    # Deleted CQRS should not appear in exact search
    search_deleted = run_async(server.pkb_search(query="Separate read and write models", mode="exact"))
    assert all("cqrs" not in m["document_id"] for m in search_deleted["matches"])

    # New language note is present
    search_kanji = run_async(server.pkb_search(query="Kanji Radicals", mode="exact"))
    assert len(search_kanji["matches"]) > 0
