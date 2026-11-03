"""Unit tests for PKB Migration & Disaster Recovery Rebuild Engine."""

from __future__ import annotations

import os
from pathlib import Path
import time
import pytest

from pkb.models import LintIssue, QueryRequest
from pkb.projections.hipporag import HippoRAGProjection
from pkb.projections.hybrid_baseline import HybridBaselineProjection
from pkb.sync_ledger import SyncLedger
from pkb.migration import MigrationEngine


@pytest.fixture
def sample_vault(tmp_path: Path) -> Path:
    vault = tmp_path / "vault"
    vault.mkdir()
    
    (vault / "note1.md").write_text(
        "---\ntitle: Attention Mechanism\ndomain: programming-ai\n---\n"
        "# Attention Mechanism\n"
        "Softmax attention computes alignment weights over key vectors. Links to [[Cognitive Load]].",
        encoding="utf-8",
    )
    (vault / "note2.md").write_text(
        "---\ntitle: Cognitive Load\ndomain: psychology-philosophy\naliases:\n  - Working Memory Bottleneck\n---\n"
        "# Cognitive Load\n"
        "Working memory limits human chunk processing. Links to [[Attention Mechanism]].",
        encoding="utf-8",
    )
    return vault


@pytest.mark.asyncio
async def test_sync_all_incremental(sample_vault: Path, tmp_path: Path):
    ledger = SyncLedger(tmp_path / "ledger.db")
    hybrid = HybridBaselineProjection(tmp_path / "hybrid.db", use_mock_embeddings=True)
    hippo = HippoRAGProjection(tmp_path / "hippo.json", use_mock_embeddings=True)
    await hybrid.init()
    await hippo.init()

    migrator = MigrationEngine(
        vault_root=sample_vault,
        ledger=ledger,
        projections={"hybrid": hybrid, "hipporag": hippo},
    )

    # Initial sync
    counts = await migrator.sync_all()
    assert counts == {"added": 2, "modified": 0, "deleted": 0}

    # Verify query on both projections
    res_hybrid = await hybrid.query(QueryRequest(query="Softmax attention", mode="exact"))
    assert len(res_hybrid.matches) > 0
    assert res_hybrid.matches[0].document_id == "note1.md"

    res_hippo = await hippo.query(QueryRequest(query="Cognitive Load", mode="associative"))
    assert len(res_hippo.matches) > 0

    # Verify ledger records
    doc1 = ledger.get_document("note1.md")
    assert doc1 is not None
    assert doc1["title"] == "Attention Mechanism"
    statuses = ledger.get_projection_statuses("note1.md")
    assert "hybrid" in statuses
    assert "hipporag" in statuses

    # Add 1 note, modify 1 note, delete 1 note
    time.sleep(0.02)
    (sample_vault / "note3.md").write_text(
        "---\ntitle: Spaced Repetition\ndomain: psychology-philosophy\n---\n"
        "# Spaced Repetition\n"
        "Expanding retrieval intervals consolidate long-term memory.",
        encoding="utf-8",
    )
    time.sleep(0.02)
    (sample_vault / "note1.md").write_text(
        "---\ntitle: Attention Mechanism\ndomain: programming-ai\n---\n"
        "# Attention Mechanism\n"
        "Softmax attention computes alignment weights over key vectors with FlashAttention tiling.",
        encoding="utf-8",
    )
    (sample_vault / "note2.md").unlink()

    counts2 = await migrator.sync_all()
    assert counts2 == {"added": 1, "modified": 1, "deleted": 1}

    # Verify note2 is deleted from projection and ledger
    res_del = await hybrid.query(QueryRequest(query="Working memory limits", mode="exact"))
    assert all(m.document_id != "note2.md" for m in res_del.matches)
    assert ledger.get_document("note2.md") is None


@pytest.mark.asyncio
async def test_rebuild_projection_single(sample_vault: Path, tmp_path: Path):
    ledger = SyncLedger(tmp_path / "ledger.db")
    hybrid = HybridBaselineProjection(tmp_path / "hybrid.db", use_mock_embeddings=True)
    await hybrid.init()

    migrator = MigrationEngine(
        vault_root=sample_vault,
        ledger=ledger,
        projections={"hybrid": hybrid},
    )
    await migrator.sync_all()

    # Rebuild single projection
    rebuilt_count = await migrator.rebuild_projection("hybrid")
    assert rebuilt_count == 2

    res = await hybrid.query(QueryRequest(query="Softmax", mode="exact"))
    assert len(res.matches) == 1
    assert res.matches[0].document_id == "note1.md"


@pytest.mark.asyncio
async def test_rebuild_projection_after_disaster_corruption(tmp_path: Path):
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    note = vault_dir / "test.md"
    content = "---\ntitle: Concept A\ndomain: programming-ai\n---\n# Concept A\nCrucial note data."
    note.write_text(content, encoding="utf-8")
    original_mtime = note.stat().st_mtime

    ledger = SyncLedger(tmp_path / "ledger.db")
    proj_db = tmp_path / "proj.db"
    projection = HybridBaselineProjection(proj_db, use_mock_embeddings=True)
    await projection.init()

    migrator = MigrationEngine(
        vault_root=vault_dir,
        ledger=ledger,
        projections={"hybrid": projection},
    )
    await migrator.sync_all()

    # Verify initial index
    res = await projection.query(QueryRequest(query="Crucial", mode="exact"))
    assert len(res.matches) == 1

    # Simulate disaster: drop/delete projection DB file completely
    proj_db.unlink()
    # Recreate empty projection
    projection = HybridBaselineProjection(proj_db, use_mock_embeddings=True)
    await projection.init()
    migrator.projections["hybrid"] = projection

    # Verify it is empty
    empty_res = await projection.query(QueryRequest(query="Crucial", mode="exact"))
    assert len(empty_res.matches) == 0

    # Disaster recovery rebuild
    rebuilt_count = await migrator.rebuild_projection("hybrid")
    assert rebuilt_count == 1

    # Verify query works and data was 100% recovered
    res_rebuilt = await projection.query(QueryRequest(query="Crucial", mode="exact"))
    assert len(res_rebuilt.matches) == 1
    assert res_rebuilt.matches[0].title == "Concept A"

    # Verify canonical markdown file was not altered in any way
    assert note.read_text(encoding="utf-8") == content
    assert note.stat().st_mtime == original_mtime


@pytest.mark.asyncio
async def test_full_rebuild_all_projections(sample_vault: Path, tmp_path: Path):
    ledger = SyncLedger(tmp_path / "ledger.db")
    hybrid = HybridBaselineProjection(tmp_path / "hybrid.db", use_mock_embeddings=True)
    hippo = HippoRAGProjection(tmp_path / "hippo.json", use_mock_embeddings=True)
    await hybrid.init()
    await hippo.init()

    migrator = MigrationEngine(
        vault_root=sample_vault,
        ledger=ledger,
        projections={"hybrid": hybrid, "hipporag": hippo},
    )

    # Calling full_rebuild directly without prior sync
    rebuilt_count = await migrator.full_rebuild()
    assert rebuilt_count == 2

    # Query hybrid
    res_hybrid = await hybrid.query(QueryRequest(query="Attention Mechanism", mode="exact"))
    assert len(res_hybrid.matches) > 0

    # Query hippo
    res_hippo = await hippo.query(QueryRequest(query="Attention Mechanism", mode="associative"))
    assert len(res_hippo.matches) > 0


@pytest.mark.asyncio
async def test_rebuild_unknown_projection(sample_vault: Path, tmp_path: Path):
    ledger = SyncLedger(tmp_path / "ledger.db")
    migrator = MigrationEngine(vault_root=sample_vault, ledger=ledger, projections={})
    with pytest.raises(ValueError, match="Unknown projection"):
        await migrator.rebuild_projection("nonexistent")


def test_validate_vault_comprehensive(tmp_path: Path):
    vault = tmp_path / "lint_vault"
    vault.mkdir()

    # 1. Valid note
    (vault / "valid.md").write_text(
        "---\ntitle: Valid Note\ndomain: programming-ai\naliases:\n  - VN\n---\n"
        "# Valid Note\nLinks to [[Target Note]] and [[Alias Target]].",
        encoding="utf-8",
    )

    # 2. Target note (has alias)
    (vault / "target.md").write_text(
        "---\ntitle: Target Note\ndomain: general\naliases:\n  - Alias Target\n---\n"
        "# Target Note\nLinks to [[Valid Note]].",
        encoding="utf-8",
    )

    # 3. Missing title
    (vault / "no_title.md").write_text(
        "---\ndomain: languages\n---\n# No Title\nSome content.",
        encoding="utf-8",
    )

    # 4. Invalid domain
    (vault / "bad_domain.md").write_text(
        "---\ntitle: Bad Domain Note\ndomain: astrology\n---\n# Bad Domain",
        encoding="utf-8",
    )

    # 5. Missing all frontmatter
    (vault / "no_frontmatter.md").write_text(
        "# Pure Markdown\nNo YAML block at all.",
        encoding="utf-8",
    )

    # 6. Broken wikilink
    (vault / "broken_links.md").write_text(
        "---\ntitle: Broken Links Note\ndomain: psychology-philosophy\n---\n"
        "# Broken Links\nLinks to [[Ghost Note]] and [[Nonexistent Concept]].",
        encoding="utf-8",
    )

    # 7. Internal and hidden folders (must be ignored)
    pkb_dir = vault / ".pkb"
    pkb_dir.mkdir()
    (pkb_dir / "internal.md").write_text("No frontmatter should be ignored", encoding="utf-8")

    hidden_dir = vault / ".obsidian"
    hidden_dir.mkdir()
    (hidden_dir / "workspace.md").write_text("Hidden obsidian note", encoding="utf-8")

    ledger = SyncLedger(tmp_path / "ledger.db")
    migrator = MigrationEngine(vault_root=vault, ledger=ledger, projections={})

    issues = migrator.validate_vault()

    doc_ids = {issue.document_id for issue in issues}
    assert "no_title.md" in doc_ids
    assert "bad_domain.md" in doc_ids
    assert "no_frontmatter.md" in doc_ids
    assert "broken_links.md" in doc_ids
    assert ".pkb/internal.md" not in doc_ids
    assert ".obsidian/workspace.md" not in doc_ids
    assert "valid.md" not in doc_ids

    # Check broken link issue details
    broken_link_issues = [i for i in issues if i.document_id == "broken_links.md"]
    assert len(broken_link_issues) == 2
    assert all(i.severity == "warning" for i in broken_link_issues)
    assert any("Ghost Note" in i.message for i in broken_link_issues)
    assert any("Nonexistent Concept" in i.message for i in broken_link_issues)

    # Check invalid domain issue
    bad_dom_issue = next(i for i in issues if i.document_id == "bad_domain.md")
    assert bad_dom_issue.severity == "error"
    assert "astrology" in bad_dom_issue.message


@pytest.mark.asyncio
async def test_query_by_text_convenience(sample_vault: Path, tmp_path: Path):
    ledger = SyncLedger(tmp_path / "ledger.db")
    hybrid = HybridBaselineProjection(tmp_path / "hybrid.db", use_mock_embeddings=True)
    await hybrid.init()

    migrator = MigrationEngine(
        vault_root=sample_vault,
        ledger=ledger,
        projections={"hybrid": hybrid},
    )
    await migrator.sync_all()

    matches = await hybrid.query_by_text("Softmax", mode="exact")
    assert len(matches) == 1
    assert matches[0].title == "Attention Mechanism"


@pytest.mark.asyncio
async def test_rebuild_all_prunes_stale_ledger_ghosts(sample_vault: Path, tmp_path: Path):
    ledger = SyncLedger(tmp_path / "ledger.db")
    hybrid = HybridBaselineProjection(tmp_path / "hybrid.db", use_mock_embeddings=True)
    await hybrid.init()

    migrator = MigrationEngine(
        vault_root=sample_vault,
        ledger=ledger,
        projections={"hybrid": hybrid},
    )
    await migrator.sync_all()
    assert ledger.get_document("note2.md") is not None

    # Delete note2 from disk without calling sync_all
    (sample_vault / "note2.md").unlink()

    # Rebuild all
    count = await migrator.rebuild_projection("all")
    assert count == 1
    # Verify note2 is purged from ledger
    assert ledger.get_document("note2.md") is None
    assert ledger.get_document("note1.md") is not None


def test_validate_vault_malformed_yaml(tmp_path: Path):
    vault = tmp_path / "malformed_vault"
    vault.mkdir()

    # Malformed YAML
    (vault / "malformed.md").write_text(
        "---\ntitle: [unclosed list\ndomain: general\n---\n# Bad YAML",
        encoding="utf-8",
    )

    ledger = SyncLedger(tmp_path / "ledger.db")
    migrator = MigrationEngine(vault_root=vault, ledger=ledger, projections={})

    issues = migrator.validate_vault()
    assert any("Malformed YAML" in i.message for i in issues)


def test_validate_vault_nested_directories(tmp_path: Path):
    vault = tmp_path / "nested_vault"
    sub1 = vault / "31-programming-ai"
    sub2 = vault / "32-psychology-philosophy"
    sub1.mkdir(parents=True)
    sub2.mkdir(parents=True)

    (sub1 / "attention.md").write_text(
        "---\ntitle: Attention\ndomain: programming-ai\n---\n# Attention\nSee [[working_memory]].",
        encoding="utf-8",
    )
    (sub2 / "working_memory.md").write_text(
        "---\ntitle: Working Memory\ndomain: psychology-philosophy\n---\n# Working Memory\nSee [[31-programming-ai/attention.md]].",
        encoding="utf-8",
    )

    ledger = SyncLedger(tmp_path / "ledger.db")
    migrator = MigrationEngine(vault_root=vault, ledger=ledger, projections={})

    issues = migrator.validate_vault()
    # Cross-directory wikilinks (one via stem, one via relative doc_id) should both be valid!
    broken_links = [i for i in issues if "Broken wikilink" in i.message]
    assert len(broken_links) == 0
