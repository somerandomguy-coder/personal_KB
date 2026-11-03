from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
import time
from typing import Any, Generator, Optional

from pkb.models import ParsedDocument
from pkb.parser import VaultParser


class SyncLedger:
    """SQLite-backed synchronization ledger tracking vault document metadata and projection states."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _connect(self) -> Generator[sqlite3.Connection, None, None]:
        """Provide a transactional SQLite connection."""
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_db(self) -> None:
        """Create tables and indices if they do not exist."""
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS documents (
                    id TEXT PRIMARY KEY,
                    content_hash TEXT NOT NULL,
                    mtime REAL NOT NULL,
                    title TEXT,
                    domain TEXT,
                    last_indexed_at REAL,
                    status TEXT NOT NULL DEFAULT 'synced'
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS projection_status (
                    projection_name TEXT NOT NULL,
                    document_id TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    indexed_at REAL NOT NULL,
                    PRIMARY KEY (projection_name, document_id)
                )
            """)
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_docs_domain ON documents(domain)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_docs_status ON documents(status)"
            )

    def scan_and_diff(
        self,
        vault_root: Path | str,
    ) -> tuple[list[ParsedDocument], list[ParsedDocument], list[str]]:
        """Scan vault for markdown notes and compare against tracked documents.

        Returns:
            tuple[list[ParsedDocument], list[ParsedDocument], list[str]]:
                - added: new files not present in the ledger
                - modified: existing files with modified content hash
                - deleted: document IDs present in ledger but missing from vault
        """
        root_path = Path(vault_root).resolve()
        if not root_path.exists():
            return [], [], []

        # 1. Fetch currently tracked documents from ledger
        with self._connect() as conn:
            cursor = conn.execute("SELECT id, content_hash, mtime FROM documents")
            tracked: dict[str, tuple[str, float]] = {
                row["id"]: (row["content_hash"], float(row["mtime"]))
                for row in cursor.fetchall()
            }

        added: list[ParsedDocument] = []
        modified: list[ParsedDocument] = []
        seen_ids: set[str] = set()

        # 2. Walk directory, skipping hidden folders and .pkb
        for current_root, dirs, files in os.walk(root_path):
            # Prune hidden directories and .pkb in-place
            dirs[:] = [d for d in dirs if not d.startswith(".") and d != ".pkb"]

            for file_name in files:
                if file_name.startswith(".") or not file_name.lower().endswith(".md"):
                    continue

                file_path = Path(current_root) / file_name
                try:
                    doc_id = file_path.resolve().relative_to(root_path).as_posix()
                except ValueError:
                    doc_id = file_path.relative_to(root_path).as_posix()

                seen_ids.add(doc_id)

                try:
                    stat_mtime = file_path.stat().st_mtime
                except OSError:
                    stat_mtime = 0.0

                if doc_id not in tracked:
                    parsed = VaultParser.parse_file(file_path, vault_root=root_path)
                    added.append(parsed)
                else:
                    db_hash, db_mtime = tracked[doc_id]
                    # Check if mtime has changed significantly
                    if abs(stat_mtime - db_mtime) > 1e-4:
                        parsed = VaultParser.parse_file(file_path, vault_root=root_path)
                        if parsed.content_hash != db_hash:
                            modified.append(parsed)

        # 3. Identify deleted files (tracked in db but no longer on disk)
        deleted: list[str] = [doc_id for doc_id in tracked if doc_id not in seen_ids]

        added.sort(key=lambda d: d.id)
        modified.sort(key=lambda d: d.id)
        deleted.sort()

        return added, modified, deleted

    def record_sync(
        self,
        doc: ParsedDocument,
        projection_names: Optional[list[str]] = None,
        status: str = "synced",
    ) -> None:
        """Upsert document record into ledger and update projection statuses."""
        if projection_names is None:
            projection_names = []

        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO documents (id, content_hash, mtime, title, domain, last_indexed_at, status)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    content_hash = excluded.content_hash,
                    mtime = excluded.mtime,
                    title = excluded.title,
                    domain = excluded.domain,
                    last_indexed_at = excluded.last_indexed_at,
                    status = excluded.status
                """,
                (
                    doc.id,
                    doc.content_hash,
                    doc.mtime,
                    doc.title,
                    doc.domain,
                    now,
                    status,
                ),
            )

            for proj in projection_names:
                conn.execute(
                    """
                    INSERT INTO projection_status (projection_name, document_id, version, indexed_at)
                    VALUES (?, ?, 1, ?)
                    ON CONFLICT(projection_name, document_id) DO UPDATE SET
                        version = projection_status.version + 1,
                        indexed_at = excluded.indexed_at
                    """,
                    (proj, doc.id, now),
                )

    def record_delete(self, doc_id: str) -> None:
        """Remove document and its projection entries from ledger."""
        with self._connect() as conn:
            conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
            conn.execute("DELETE FROM projection_status WHERE document_id = ?", (doc_id,))

    def get_document(self, doc_id: str) -> Optional[dict[str, Any]]:
        """Retrieve a single document row by id."""
        with self._connect() as conn:
            cursor = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,))
            row = cursor.fetchone()
            return dict(row) if row else None

    def get_all_documents(self) -> list[dict[str, Any]]:
        """Retrieve all documents tracked in the ledger."""
        with self._connect() as conn:
            cursor = conn.execute("SELECT * FROM documents ORDER BY id ASC")
            return [dict(row) for row in cursor.fetchall()]

    def get_projection_statuses(self, doc_id: str) -> dict[str, dict[str, Any]]:
        """Retrieve projection sync statuses for a specific document."""
        with self._connect() as conn:
            cursor = conn.execute(
                "SELECT projection_name, version, indexed_at FROM projection_status WHERE document_id = ?",
                (doc_id,),
            )
            return {
                row["projection_name"]: {
                    "version": row["version"],
                    "indexed_at": row["indexed_at"],
                }
                for row in cursor.fetchall()
            }

    def clear_projection_status(self, projection_name: str) -> None:
        """Clear all entries for a given projection name."""
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM projection_status WHERE projection_name = ?",
                (projection_name,),
            )

    def get_stats(self) -> dict[str, Any]:
        """Return ledger aggregate statistics."""
        with self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
            synced = conn.execute(
                "SELECT COUNT(*) FROM documents WHERE status = 'synced'"
            ).fetchone()[0]
            pending = conn.execute(
                "SELECT COUNT(*) FROM documents WHERE status = 'pending'"
            ).fetchone()[0]

            cursor = conn.execute(
                """
                SELECT COALESCE(domain, 'general') as dom, COUNT(*) 
                FROM documents 
                GROUP BY COALESCE(domain, 'general')
                """
            )
            domain_counts: dict[str, int] = {
                row[0]: row[1] for row in cursor.fetchall()
            }

        return {
            "total_documents": total,
            "synced_documents": synced,
            "pending_documents": pending,
            "domains": domain_counts,
            "by_domain": domain_counts,
        }
