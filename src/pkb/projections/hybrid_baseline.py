"""Hybrid Baseline Read Projection (SQLite FTS5 BM25 + Vector Embeddings + RRF)."""

from __future__ import annotations

from collections import defaultdict
from contextlib import contextmanager
import hashlib
from pathlib import Path
import re
import sqlite3
import time
from typing import Any, Generator, Optional

import numpy as np

from pkb.models import ParsedDocument, QueryRequest, QueryResponse, SearchMatch
from pkb.projections.base import IProjectionEngine


class HybridBaselineProjection(IProjectionEngine):
    """Projection engine combining SQLite FTS5 for BM25 search, dense vectors, and RRF."""

    def __init__(
        self,
        db_path: Path | str,
        embedding_model: str = "BAAI/bge-small-en-v1.5",
        use_mock_embeddings: bool = False,
    ) -> None:
        self.db_path = Path(db_path).resolve()
        self.embedding_model = embedding_model
        self.use_mock_embeddings = use_mock_embeddings
        self._model: Any = None

        if str(self.db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _connect(self) -> Generator[sqlite3.Connection, None, None]:
        """Context manager providing a transactional SQLite connection with Row factory."""
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_db(self) -> None:
        """Initialize database tables and schema."""
        with self._connect() as conn:
            if str(self.db_path) != ":memory:":
                conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
            conn.execute("""
                CREATE VIRTUAL TABLE IF NOT EXISTS fts_notes USING fts5(
                    doc_id UNINDEXED,
                    title,
                    domain,
                    content,
                    wikilinks
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS vector_notes (
                    doc_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    domain TEXT NOT NULL,
                    content TEXT NOT NULL,
                    embedding BLOB NOT NULL
                )
            """)
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_vector_notes_domain ON vector_notes(domain)"
            )

    async def init(self) -> None:
        """Initialize projection resources and preload model if applicable."""
        self._init_db()
        if not self.use_mock_embeddings and self._model is None:
            self._get_model()

    @staticmethod
    def _mock_embed(text: str, dim: int = 384) -> np.ndarray:
        """Deterministic hashed token frequency embedding for lightning-fast unit tests."""
        v = np.zeros(dim, dtype=np.float32)
        tokens = re.findall(r"\w+", text.lower())
        for token in tokens:
            idx = int(hashlib.md5(token.encode("utf-8")).hexdigest(), 16) % dim
            v[idx] += 1.0
        norm = float(np.linalg.norm(v))
        return v / norm if norm > 0.0 else v

    def _get_model(self) -> Any:
        """Lazily initialize FastEmbed model."""
        if self._model is None:
            from fastembed import TextEmbedding

            self._model = TextEmbedding(model_name=self.embedding_model)
        return self._model

    def _embed(self, text: str) -> np.ndarray:
        """Generate a dense vector embedding for the given text."""
        if self.use_mock_embeddings:
            return self._mock_embed(text)
        model = self._get_model()
        embeddings = list(model.embed([text]))
        vec = np.asarray(embeddings[0], dtype=np.float32)
        norm = float(np.linalg.norm(vec))
        return vec / norm if norm > 0.0 else vec

    @staticmethod
    def _extract_snippet(text: str, max_chars: int = 200) -> str:
        """Extract a readable snippet of text up to max_chars."""
        cleaned = " ".join(text.strip().split())
        if len(cleaned) <= max_chars:
            return cleaned
        trimmed = cleaned[:max_chars].rsplit(" ", 1)[0]
        return f"{trimmed}..."

    @staticmethod
    def _format_fts_query(raw_query: str) -> Optional[str]:
        """Convert a user query into a safe FTS5 MATCH expression."""
        tokens = re.findall(r"\w+", raw_query)
        if not tokens:
            return None
        # Exclude single character words if multiple words exist to avoid noise (e.g. s in Bjork's)
        filtered = [t for t in tokens if len(t) > 1]
        if not filtered:
            filtered = tokens
        return " OR ".join(f'"{t}"' for t in filtered)

    async def index_document(self, doc: ParsedDocument) -> None:
        """Incrementally index or update a single document."""
        wikilinks_text = " ".join(doc.wikilinks)
        embed_text = f"{doc.title}\n\n{doc.content}"
        vec = self._embed(embed_text)
        embedding_blob = vec.tobytes()

        with self._connect() as conn:
            conn.execute("DELETE FROM fts_notes WHERE doc_id = ?", (doc.id,))
            conn.execute(
                """
                INSERT INTO fts_notes (doc_id, title, domain, content, wikilinks)
                VALUES (?, ?, ?, ?, ?)
                """,
                (doc.id, doc.title, doc.domain, doc.content, wikilinks_text),
            )
            conn.execute(
                """
                INSERT INTO vector_notes (doc_id, title, domain, content, embedding)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(doc_id) DO UPDATE SET
                    title = excluded.title,
                    domain = excluded.domain,
                    content = excluded.content,
                    embedding = excluded.embedding
                """,
                (doc.id, doc.title, doc.domain, doc.content, embedding_blob),
            )

    async def delete_document(self, doc_id: str) -> None:
        """Remove a document from all projection tables."""
        with self._connect() as conn:
            conn.execute("DELETE FROM fts_notes WHERE doc_id = ?", (doc_id,))
            conn.execute("DELETE FROM vector_notes WHERE doc_id = ?", (doc_id,))

    async def clear(self) -> None:
        """Wipe projection tables for a fresh rebuild."""
        with self._connect() as conn:
            conn.execute("DROP TABLE IF EXISTS fts_notes")
            conn.execute("DROP TABLE IF EXISTS vector_notes")
        self._init_db()

    def _query_exact(self, request: QueryRequest, limit: int) -> list[SearchMatch]:
        """Execute BM25 search via SQLite FTS5."""
        fts_query = self._format_fts_query(request.query)
        if not fts_query:
            return []

        sql = """
            SELECT
                doc_id,
                title,
                domain,
                content,
                bm25(fts_notes) AS bm25_score,
                snippet(fts_notes, -1, '', '', '...', 25) AS snip
            FROM fts_notes
            WHERE fts_notes MATCH ?
        """
        params: list[Any] = [fts_query]
        if request.domain_filter:
            sql += " AND domain = ?"
            params.append(request.domain_filter)

        sql += " ORDER BY bm25(fts_notes) ASC LIMIT ?"
        params.append(limit)

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()

        matches = []
        for row in rows:
            raw_bm25 = float(row["bm25_score"])
            score = -raw_bm25
            snip = str(row["snip"]).strip() if row["snip"] else ""
            if not snip:
                snip = self._extract_snippet(row["content"])
            matches.append(
                SearchMatch(
                    document_id=row["doc_id"],
                    title=row["title"],
                    score=round(score, 6),
                    snippet=snip,
                    hop_count=1,
                    path=[row["doc_id"]],
                )
            )
        return matches

    def _query_vector(self, request: QueryRequest, limit: int) -> list[SearchMatch]:
        """Execute dense vector similarity search."""
        tokens = re.findall(r"\w+", request.query)
        if not tokens:
            return []

        query_vec = self._embed(request.query)
        q_norm = float(np.linalg.norm(query_vec))
        if q_norm == 0.0:
            return []

        sql = "SELECT doc_id, title, domain, content, embedding FROM vector_notes"
        params: list[Any] = []
        if request.domain_filter:
            sql += " WHERE domain = ?"
            params.append(request.domain_filter)

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()

        if not rows:
            return []

        scored_items = []
        for row in rows:
            doc_vec = np.frombuffer(row["embedding"], dtype=np.float32)
            d_norm = float(np.linalg.norm(doc_vec))
            if d_norm == 0.0:
                sim = 0.0
            else:
                sim = float(np.dot(query_vec, doc_vec) / (q_norm * d_norm))
            scored_items.append((sim, row))

        scored_items.sort(key=lambda x: x[0], reverse=True)

        matches = []
        for sim, row in scored_items[:limit]:
            matches.append(
                SearchMatch(
                    document_id=row["doc_id"],
                    title=row["title"],
                    score=round(sim, 6),
                    snippet=self._extract_snippet(row["content"]),
                    hop_count=1,
                    path=[row["doc_id"]],
                )
            )
        return matches

    def _query_hybrid(self, request: QueryRequest, k: int = 60) -> list[SearchMatch]:
        """Merge BM25 and Dense Vector search results using Reciprocal Rank Fusion (RRF)."""
        candidate_k = max(request.top_k * 5, 50)
        bm25_matches = self._query_exact(request, limit=candidate_k)
        vector_matches = self._query_vector(request, limit=candidate_k)

        rrf_scores: dict[str, float] = defaultdict(float)
        metadata: dict[str, dict[str, str]] = {}

        for rank, match in enumerate(bm25_matches, start=1):
            rrf_scores[match.document_id] += 1.0 / (k + rank)
            metadata[match.document_id] = {
                "title": match.title,
                "snippet": match.snippet,
            }

        for rank, match in enumerate(vector_matches, start=1):
            rrf_scores[match.document_id] += 1.0 / (k + rank)
            if match.document_id not in metadata:
                metadata[match.document_id] = {
                    "title": match.title,
                    "snippet": match.snippet,
                }
            elif not metadata[match.document_id]["snippet"]:
                metadata[match.document_id]["snippet"] = match.snippet

        sorted_docs = sorted(rrf_scores.items(), key=lambda x: x[1], reverse=True)
        top_docs = sorted_docs[: request.top_k]

        matches = []
        for doc_id, score in top_docs:
            matches.append(
                SearchMatch(
                    document_id=doc_id,
                    title=metadata[doc_id]["title"],
                    score=round(score, 6),
                    snippet=metadata[doc_id]["snippet"],
                    hop_count=1,
                    path=[doc_id],
                )
            )
        return matches

    async def query(self, request: QueryRequest) -> QueryResponse:
        """Execute a retrieval query against the projection."""
        start_time = time.perf_counter()
        query_text = request.query.strip() if request.query else ""
        if not query_text:
            return QueryResponse(matches=[], associative_bridges=[], query_time_ms=0.0)

        mode = request.mode.lower() if request.mode else "hybrid"
        if mode == "exact":
            matches = self._query_exact(request, limit=request.top_k)
        elif mode == "vector":
            matches = self._query_vector(request, limit=request.top_k)
        else:
            matches = self._query_hybrid(request)

        elapsed_ms = (time.perf_counter() - start_time) * 1000.0
        return QueryResponse(
            matches=matches,
            associative_bridges=[],
            query_time_ms=round(elapsed_ms, 2),
        )

    async def query_by_text(self, text: str, mode: str = "hybrid") -> list[SearchMatch]:
        """Convenience method to query by raw text and return list of matches."""
        response = await self.query(QueryRequest(query=text, mode=mode))
        return response.matches
