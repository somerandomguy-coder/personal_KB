from __future__ import annotations

import os
from pathlib import Path
import sqlite3
import time

import pytest

from pkb.parser import VaultParser
from pkb.sync_ledger import SyncLedger


def test_sync_ledger_init(tmp_path: Path):
    db_path = tmp_path / "subdir" / "sync_ledger.db"
    ledger = SyncLedger(db_path)

    assert db_path.exists()
    conn = sqlite3.connect(str(db_path))
    cursor = conn.cursor()

    # Check documents table columns
    cursor.execute("PRAGMA table_info(documents)")
    doc_cols = {row[1]: row[2] for row in cursor.fetchall()}
    assert "id" in doc_cols
    assert "content_hash" in doc_cols
    assert "mtime" in doc_cols
    assert "title" in doc_cols
    assert "domain" in doc_cols
    assert "last_indexed_at" in doc_cols
    assert "status" in doc_cols

    # Check projection_status table columns
    cursor.execute("PRAGMA table_info(projection_status)")
    proj_cols = {row[1]: row[2] for row in cursor.fetchall()}
    assert "projection_name" in proj_cols
    assert "document_id" in proj_cols
    assert "version" in proj_cols
    assert "indexed_at" in proj_cols

    conn.close()


def test_scan_and_diff_add_modify_delete(tmp_path: Path):
    db_path = tmp_path / "sync_ledger.db"
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()

    ledger = SyncLedger(db_path)

    # 1. Add files, including nested and hidden/.pkb files
    note1 = vault_dir / "note1.md"
    note1.write_text("# Note 1\nContent 1", encoding="utf-8")

    sub_dir = vault_dir / "30-permanent-zettelkasten" / "31-programming-ai"
    sub_dir.mkdir(parents=True)
    note2 = sub_dir / "concept.md"
    note2.write_text(
        "---\ntitle: Concept\ndomain: programming-ai\n---\n# Concept\nDetails",
        encoding="utf-8",
    )

    # Ignored files
    pkb_dir = vault_dir / ".pkb"
    pkb_dir.mkdir()
    (pkb_dir / "internal.md").write_text("Ignore me", encoding="utf-8")

    git_dir = vault_dir / ".git"
    git_dir.mkdir()
    (git_dir / "config.md").write_text("Ignore me", encoding="utf-8")

    hidden_file = vault_dir / ".secret.md"
    hidden_file.write_text("Ignore me", encoding="utf-8")

    added, modified, deleted = ledger.scan_and_diff(vault_dir)
    added_ids = {d.id for d in added}
    assert added_ids == {"note1.md", "30-permanent-zettelkasten/31-programming-ai/concept.md"}
    assert len(modified) == 0
    assert len(deleted) == 0

    # Record sync for both added docs
    for doc in added:
        ledger.record_sync(doc, projection_names=["hybrid"])

    # Second scan: no changes
    added2, modified2, deleted2 = ledger.scan_and_diff(vault_dir)
    assert len(added2) == 0
    assert len(modified2) == 0
    assert len(deleted2) == 0

    # 2. Modify note1
    # Sleep slightly to ensure mtime advances if needed
    time.sleep(0.01)
    note1.write_text("# Note 1\nModified content", encoding="utf-8")

    added3, modified3, deleted3 = ledger.scan_and_diff(vault_dir)
    assert len(added3) == 0
    assert len(modified3) == 1
    assert modified3[0].id == "note1.md"
    assert len(deleted3) == 0

    # Record sync for modified note1
    ledger.record_sync(modified3[0], projection_names=["hybrid", "hipporag"])

    # 3. Delete note1
    note1.unlink()
    added4, modified4, deleted4 = ledger.scan_and_diff(vault_dir)
    assert len(added4) == 0
    assert len(modified4) == 0
    assert len(deleted4) == 1
    assert deleted4[0] == "note1.md"

    ledger.record_delete(deleted4[0])

    # Scan after delete record
    added5, modified5, deleted5 = ledger.scan_and_diff(vault_dir)
    assert len(added5) == 0
    assert len(modified5) == 0
    assert len(deleted5) == 0


def test_projection_version_tracking(tmp_path: Path):
    db_path = tmp_path / "sync_ledger.db"
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()

    ledger = SyncLedger(db_path)
    note = vault_dir / "doc.md"
    note.write_text("# Doc\nHello", encoding="utf-8")

    doc = VaultParser.parse_file(note, vault_root=vault_dir)
    ledger.record_sync(doc, projection_names=["projA", "projB"])

    statuses = ledger.get_projection_statuses("doc.md")
    assert "projA" in statuses
    assert statuses["projA"]["version"] == 1
    assert "projB" in statuses
    assert statuses["projB"]["version"] == 1

    # Update sync again with projA
    ledger.record_sync(doc, projection_names=["projA"])
    statuses_updated = ledger.get_projection_statuses("doc.md")
    assert statuses_updated["projA"]["version"] == 2
    assert statuses_updated["projB"]["version"] == 1


def test_get_stats(tmp_path: Path):
    db_path = tmp_path / "sync_ledger.db"
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()

    ledger = SyncLedger(db_path)

    # Initial stats
    empty_stats = ledger.get_stats()
    assert empty_stats["total_documents"] == 0
    assert empty_stats["synced_documents"] == 0
    assert empty_stats["pending_documents"] == 0
    assert empty_stats["domains"] == {}

    # Add notes across domains
    note_ai = vault_dir / "ai.md"
    note_ai.write_text("---\ntitle: AI\ndomain: programming-ai\n---\n# AI", encoding="utf-8")
    doc_ai = VaultParser.parse_file(note_ai, vault_root=vault_dir)
    ledger.record_sync(doc_ai)

    note_phil = vault_dir / "phil.md"
    note_phil.write_text("---\ntitle: Phil\ndomain: psychology-philosophy\n---\n# Phil", encoding="utf-8")
    doc_phil = VaultParser.parse_file(note_phil, vault_root=vault_dir)
    ledger.record_sync(doc_phil)

    stats = ledger.get_stats()
    assert stats["total_documents"] == 2
    assert stats["synced_documents"] == 2
    assert stats["pending_documents"] == 0
    assert stats["domains"]["programming-ai"] == 1
    assert stats["domains"]["psychology-philosophy"] == 1
    assert stats["by_domain"]["programming-ai"] == 1


def test_mtime_touch_without_content_change(tmp_path: Path):
    db_path = tmp_path / "sync_ledger.db"
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()

    ledger = SyncLedger(db_path)
    note = vault_dir / "touch_test.md"
    content = "# Untouched Content\nExact body text."
    note.write_text(content, encoding="utf-8")

    added, modified, deleted = ledger.scan_and_diff(vault_dir)
    assert len(added) == 1
    ledger.record_sync(added[0])

    # Touch file with new mtime but identical content
    new_mtime = time.time() + 10.0
    os.utime(note, (new_mtime, new_mtime))

    added2, modified2, deleted2 = ledger.scan_and_diff(vault_dir)
    assert len(added2) == 0
    assert len(modified2) == 0
    assert len(deleted2) == 0


def test_get_document_and_all_documents(tmp_path: Path):
    db_path = tmp_path / "sync_ledger.db"
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()

    ledger = SyncLedger(db_path)
    assert ledger.get_document("nonexistent.md") is None
    assert ledger.get_all_documents() == []

    note = vault_dir / "test.md"
    note.write_text("# Test\nBody", encoding="utf-8")
    doc = VaultParser.parse_file(note, vault_root=vault_dir)
    ledger.record_sync(doc, projection_names=["hybrid"])

    retrieved = ledger.get_document("test.md")
    assert retrieved is not None
    assert retrieved["id"] == "test.md"
    assert retrieved["title"] == "Test"
    assert retrieved["status"] == "synced"

    all_docs = ledger.get_all_documents()
    assert len(all_docs) == 1
    assert all_docs[0]["id"] == "test.md"

    # Test clear_projection_status
    ledger.clear_projection_status("hybrid")
    statuses = ledger.get_projection_statuses("test.md")
    assert "hybrid" not in statuses


def test_scan_nonexistent_vault(tmp_path: Path):
    ledger = SyncLedger(tmp_path / "ledger.db")
    added, modified, deleted = ledger.scan_and_diff(tmp_path / "does_not_exist")
    assert added == []
    assert modified == []
    assert deleted == []
