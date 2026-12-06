"""HippoRAG 2 Read Projection (Triples, Synonyms & Personalized PageRank).

Implements the Hippocampal Indexing Theory for associative retrieval:
- Open-IE triple extraction linking subject, predicate, and object
- Phrase nodes, passage nodes, and predicate edges
- Dense synonym graph construction via embedding cosine similarity (> tau)
- Personalized PageRank (PPR) matrix diffusion over multi-hop paths
- Associative bridge discovery connecting distant concepts across knowledge domains
"""

from __future__ import annotations

from collections import deque
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import time
from typing import Any, Callable, Generator, Optional

import numpy as np

from pkb.models import ParsedDocument, QueryRequest, QueryResponse, SearchMatch
from pkb.projections.base import IProjectionEngine


class HippoRAGProjection(IProjectionEngine):
    """HippoRAG 2 associative retrieval projection engine."""

    def __init__(
        self,
        graph_path: Path | str,
        embedding_model: str = "BAAI/bge-small-en-v1.5",
        use_mock_embeddings: bool = False,
        use_mock_extractor: bool = False,
        synonym_threshold: float = 0.8,
        damping_factor: float = 0.85,
        max_ppr_iterations: int = 30,
        ppr_convergence_tol: float = 1e-5,
        llm_extractor: Optional[Callable[[str], list[tuple[str, str, str]]]] = None,
    ) -> None:
        self.graph_path = str(graph_path)
        self.embedding_model = embedding_model
        self.use_mock_embeddings = use_mock_embeddings
        self.use_mock_extractor = use_mock_extractor
        self.synonym_threshold = synonym_threshold
        self.damping_factor = damping_factor
        self.max_ppr_iterations = max_ppr_iterations
        self.ppr_convergence_tol = ppr_convergence_tol
        self.llm_extractor = llm_extractor

        self._model: Any = None

        # Graph in-memory state:
        # _nodes: dict[node_id, dict[str, Any]]
        # node types: "passage" | "phrase"
        self._nodes: dict[str, dict[str, Any]] = {}
        # _edges: list[dict[str, Any]] with {source, target, relation, weight}
        self._edges: list[dict[str, Any]] = []
        # _adj: dict[node_id, dict[neighbor_id, float]] (undirected symmetric weights)
        self._adj: dict[str, dict[str, float]] = {}
        # _phrase_embeddings: dict[phrase_id, np.ndarray]
        self._phrase_embeddings: dict[str, np.ndarray] = {}

    def _get_model(self) -> Any:
        """Lazily initialize FastEmbed model if mock embeddings not used."""
        if self._model is None and not self.use_mock_embeddings:
            from fastembed import TextEmbedding

            self._model = TextEmbedding(model_name=self.embedding_model)
        return self._model

    def _mock_embed(self, text: str, dim: int = 384) -> np.ndarray:
        """Deterministic token-frequency embedding for lightning-fast unit tests."""
        v = np.zeros(dim, dtype=np.float32)
        tokens = re.findall(r"\w+", text.lower())
        for token in tokens:
            idx = int(hashlib.md5(token.encode("utf-8")).hexdigest(), 16) % dim
            v[idx] += 1.0
        norm = float(np.linalg.norm(v))
        return v / norm if norm > 0.0 else v

    def _embed(self, text: str) -> np.ndarray:
        """Generate normalized dense embedding for a phrase or query."""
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

    # --------------------------------------------------------------------------
    # Triple Extraction
    # --------------------------------------------------------------------------

    def extract_triples(self, text: str) -> list[tuple[str, str, str]]:
        """Extract Open-IE (subject, predicate, object) triples from text."""
        if self.llm_extractor is not None and not self.use_mock_extractor:
            return self.llm_extractor(text)

        triples: list[tuple[str, str, str]] = []

        # Split into sentences or lines
        sentences = re.split(r"[.\n;]+", text)
        for raw_sentence in sentences:
            sentence = raw_sentence.strip()
            if not sentence:
                continue

            # Strip leading markdown symbols
            clean_s = re.sub(r"^[\s#*\->]+", "", sentence).strip()
            if not clean_s:
                continue

            # Check for multi-clause connectors like 'to <verb>', 'similar to', 'and <verb>'
            # Example: "FlashAttention tiles matrix multiplication to circumvent IO bandwidth bottlenecks in Standard Attention."
            # Example: "Working memory bottleneck restricts chunk processing capacity similar to hardware IO bandwidth."
            # Example: "Active retrieval practice strengthens synaptic connections and boosts memory consolidation."

            # Pattern 1: Subject + Verb + Object + "to" + Verb2 + Object2
            m_comp = re.match(
                r"^([A-Za-z0-9_\-\s]+?)\s+(tiles|restricts?|limits|builds|causes|connects to|leads to|computes|strengthens?|boosts?|is an?|is|are|uses|contains|produces|circumvents?)\s+([A-Za-z0-9_\-\s]+?)\s+to\s+(circumvent|restrict|limit|build|boost|strengthen|produce|enable)\s+([A-Za-z0-9_\-\s]+)$",
                clean_s,
                re.IGNORECASE,
            )
            if m_comp:
                subj = m_comp.group(1).strip()
                v1 = m_comp.group(2).strip()
                o1 = m_comp.group(3).strip()
                v2 = m_comp.group(4).strip()
                o2 = m_comp.group(5).strip()

                triples.append((subj, v1, o1))

                # If o2 has preposition like "in Standard Attention", split
                prep_m = re.match(r"^(.*?)\s+(in|of|for|with)\s+([A-Z][A-Za-z0-9_\-\s]+)$", o2)
                if prep_m:
                    sub_o = prep_m.group(1).strip()
                    prep_target = prep_m.group(3).strip()
                    triples.append((subj, v2, sub_o))
                    triples.append((subj, "relates to", prep_target))
                else:
                    triples.append((subj, v2, o2))
                continue

            # Pattern 2: Subject + Verb + Object + "similar to" + Object2
            m_sim = re.match(
                r"^([A-Za-z0-9_\-\s]+?)\s+(restricts?|limits|tiles|circumvents?|builds|causes|connects to|leads to|computes|strengthens?|boosts?|is an?|is|are)\s+([A-Za-z0-9_\-\s]+?)\s+similar to\s+([A-Za-z0-9_\-\s]+)$",
                clean_s,
                re.IGNORECASE,
            )
            if m_sim:
                subj = m_sim.group(1).strip()
                pred = m_sim.group(2).strip()
                obj1 = m_sim.group(3).strip()
                obj2 = m_sim.group(4).strip()
                triples.append((subj, pred, obj1))
                triples.append((subj, "similar to", obj2))
                continue

            # Pattern 3: Subject + Verb1 + Object1 + "and" + Verb2 + Object2
            m_and = re.match(
                r"^([A-Za-z0-9_\-\s]+?)\s+(strengthens?|boosts?|builds|causes|improves?|restricts?|tiles)\s+([A-Za-z0-9_\-\s]+?)\s+and\s+(boosts?|strengthens?|builds|causes|improves?|enables?)\s+([A-Za-z0-9_\-\s]+)$",
                clean_s,
                re.IGNORECASE,
            )
            if m_and:
                subj = m_and.group(1).strip()
                v1 = m_and.group(2).strip()
                o1 = m_and.group(3).strip()
                v2 = m_and.group(4).strip()
                o2 = m_and.group(5).strip()
                triples.append((subj, v1, o1))
                triples.append((subj, v2, o2))
                continue

            # Pattern 4: General Subject + Predicate + Object
            pred_pattern = (
                r"\b(tiles|circumvents?|restricts?|limits?|builds?|causes?|caused by|"
                r"connects to|leads to|similar to|computes?|is an?|is|are|was|were|"
                r"has|have|uses?|relies on|contains?|strengthens?|boosts?|"
                r"reduces?|enables?|inhibits?|relates to|developed|develops|"
                r"improves?|references?|links to)\b"
            )
            m_gen = re.search(pred_pattern, clean_s, re.IGNORECASE)
            if m_gen:
                pred = m_gen.group(0).strip()
                subj = clean_s[: m_gen.start()].strip()
                obj = clean_s[m_gen.end() :].strip()
                if subj and obj:
                    triples.append((subj, pred, obj))

        return triples

    # --------------------------------------------------------------------------
    # Graph Operations
    # --------------------------------------------------------------------------

    def _add_node(self, node_id: str, node_type: str, **kwargs: Any) -> None:
        """Add or update a node in the graph."""
        if node_id not in self._nodes:
            self._nodes[node_id] = {
                "id": node_id,
                "type": node_type,
                "name": kwargs.get("name", node_id),
                **kwargs,
            }
            if node_id not in self._adj:
                self._adj[node_id] = {}
        else:
            self._nodes[node_id].update(kwargs)

    def _add_edge(
        self,
        source: str,
        target: str,
        relation: str,
        weight: float = 1.0,
        doc_id: Optional[str] = None,
    ) -> None:
        """Add an undirected edge between two nodes with a relation and weight.

        doc_id records which document produced the edge, so re-indexing or deleting
        that document can remove exactly its contributions. Synonym edges have none.
        """
        if source == target:
            return

        self._edges.append({
            "source": source,
            "target": target,
            "relation": relation,
            "weight": weight,
            "doc_id": doc_id,
        })

        if source not in self._adj:
            self._adj[source] = {}
        if target not in self._adj:
            self._adj[target] = {}

        # Symmetrically maintain max edge weight
        current_w1 = self._adj[source].get(target, 0.0)
        self._adj[source][target] = max(current_w1, weight)

        current_w2 = self._adj[target].get(source, 0.0)
        self._adj[target][source] = max(current_w2, weight)

    def get_nodes(self) -> dict[str, dict[str, Any]]:
        """Return all nodes in the graph."""
        return self._nodes

    def get_edges(self) -> list[dict[str, Any]]:
        """Return all edges in the graph."""
        return self._edges

    # --------------------------------------------------------------------------
    # Persistence
    # --------------------------------------------------------------------------

    def _save(self) -> None:
        """Persist graph state to disk (JSON or SQLite) if not in-memory."""
        if self.graph_path == ":memory:":
            return

        p = Path(self.graph_path)
        p.parent.mkdir(parents=True, exist_ok=True)

        if p.suffix in (".db", ".sqlite"):
            self._save_sqlite(p)
        else:
            self._save_json(p)

    def _load(self) -> None:
        """Load graph state from disk if available."""
        if self.graph_path == ":memory:":
            return

        p = Path(self.graph_path)
        if not p.exists():
            return

        if p.suffix in (".db", ".sqlite"):
            self._load_sqlite(p)
        else:
            self._load_json(p)

    def _save_json(self, path: Path) -> None:
        """Save graph state to a JSON file."""
        data = {
            "nodes": self._nodes,
            "edges": self._edges,
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

    def _load_json(self, path: Path) -> None:
        """Load graph state from a JSON file."""
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)

        self._nodes = data.get("nodes", {})
        self._edges = data.get("edges", [])
        self._adj.clear()
        for node_id in self._nodes:
            self._adj[node_id] = {}

        for edge in self._edges:
            s = edge["source"]
            t = edge["target"]
            w = float(edge.get("weight", 1.0))
            if s not in self._adj:
                self._adj[s] = {}
            if t not in self._adj:
                self._adj[t] = {}
            self._adj[s][t] = max(self._adj[s].get(t, 0.0), w)
            self._adj[t][s] = max(self._adj[t].get(s, 0.0), w)

    def _save_sqlite(self, path: Path) -> None:
        """Save graph state to SQLite database."""
        conn = sqlite3.connect(str(path))
        try:
            with conn:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS hipporag_nodes (
                        id TEXT PRIMARY KEY,
                        type TEXT NOT NULL,
                        name TEXT NOT NULL,
                        title TEXT,
                        domain TEXT,
                        snippet TEXT,
                        content TEXT
                    )
                """)
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS hipporag_edges (
                        source TEXT NOT NULL,
                        target TEXT NOT NULL,
                        relation TEXT NOT NULL,
                        weight REAL NOT NULL,
                        doc_id TEXT
                    )
                """)
                conn.execute("DELETE FROM hipporag_nodes")
                conn.execute("DELETE FROM hipporag_edges")

                for n_id, n_data in self._nodes.items():
                    conn.execute(
                        """
                        INSERT INTO hipporag_nodes (id, type, name, title, domain, snippet, content)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            n_id,
                            n_data.get("type", "phrase"),
                            n_data.get("name", n_id),
                            n_data.get("title", ""),
                            n_data.get("domain", ""),
                            n_data.get("snippet", ""),
                            n_data.get("content", ""),
                        ),
                    )

                for e in self._edges:
                    conn.execute(
                        """
                        INSERT INTO hipporag_edges (source, target, relation, weight, doc_id)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (e["source"], e["target"], e["relation"], e["weight"], e.get("doc_id")),
                    )
        finally:
            conn.close()

    def _load_sqlite(self, path: Path) -> None:
        """Load graph state from SQLite database."""
        conn = sqlite3.connect(str(path))
        conn.row_factory = sqlite3.Row
        try:
            cur = conn.cursor()
            cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='hipporag_nodes'")
            if not cur.fetchone():
                return

            self._nodes.clear()
            self._edges.clear()
            self._adj.clear()

            cur.execute("SELECT id, type, name, title, domain, snippet, content FROM hipporag_nodes")
            for row in cur.fetchall():
                n_id = row["id"]
                self._nodes[n_id] = dict(row)
                self._adj[n_id] = {}

            edge_cols = {r[1] for r in cur.execute("PRAGMA table_info(hipporag_edges)")}
            doc_col = "doc_id" if "doc_id" in edge_cols else "NULL AS doc_id"
            cur.execute(f"SELECT source, target, relation, weight, {doc_col} FROM hipporag_edges")
            for row in cur.fetchall():
                e = dict(row)
                self._edges.append(e)
                s, t, w = e["source"], e["target"], float(e["weight"])
                if s not in self._adj:
                    self._adj[s] = {}
                if t not in self._adj:
                    self._adj[t] = {}
                self._adj[s][t] = max(self._adj[s].get(t, 0.0), w)
                self._adj[t][s] = max(self._adj[t].get(s, 0.0), w)
        finally:
            conn.close()

    # --------------------------------------------------------------------------
    # IProjectionEngine Lifecycle
    # --------------------------------------------------------------------------

    async def init(self) -> None:
        """Initialize projection resources and load persisted graph if available."""
        self._load()
        if not self.use_mock_embeddings and self._model is None:
            self._get_model()

    async def clear(self) -> None:
        """Wipe the graph projection for a fresh rebuild."""
        self._nodes.clear()
        self._edges.clear()
        self._adj.clear()
        self._phrase_embeddings.clear()
        self._save()

    async def index_document(self, doc: ParsedDocument) -> None:
        """Incrementally index a document: extract triples, link passages, and add synonym bridges."""
        # 0. Re-indexing an edited note must not keep links from its old text
        self._remove_document_contributions(doc.id)

        # 1. Add Passage Node
        snippet = self._extract_snippet(doc.content)
        self._add_node(
            node_id=doc.id,
            node_type="passage",
            name=doc.title,
            title=doc.title,
            domain=doc.domain,
            snippet=snippet,
            content=doc.content,
        )

        # 2. Extract Triples & Entities
        triples = self.extract_triples(doc.content)
        new_phrases: set[str] = set()

        # Connect Title Entity
        self._add_node(doc.title, "phrase")
        new_phrases.add(doc.title)
        self._add_edge(doc.id, doc.title, "has_title", 1.0, doc_id=doc.id)

        # Connect Wikilink Entities
        for link in doc.wikilinks:
            clean_link = link.strip()
            if clean_link:
                self._add_node(clean_link, "phrase")
                new_phrases.add(clean_link)
                self._add_edge(doc.id, clean_link, "mentions", 1.0, doc_id=doc.id)
                self._add_edge(doc.title, clean_link, "links to", 1.0, doc_id=doc.id)

        # Connect Triple Entities & Predicates
        for s, p, o in triples:
            subj = s.strip()
            obj = o.strip()
            if subj:
                self._add_node(subj, "phrase")
                new_phrases.add(subj)
                self._add_edge(doc.id, subj, "mentions", 1.0, doc_id=doc.id)
            if obj:
                self._add_node(obj, "phrase")
                new_phrases.add(obj)
                self._add_edge(doc.id, obj, "mentions", 1.0, doc_id=doc.id)
            if subj and obj:
                self._add_edge(subj, obj, p, 1.0, doc_id=doc.id)

        # 3. Dense Synonym Bridge Construction
        # Compute embeddings for new phrase nodes
        for phrase in new_phrases:
            if phrase not in self._phrase_embeddings:
                self._phrase_embeddings[phrase] = self._embed(phrase)

        # Compare new phrase embeddings with all other phrase nodes
        existing_phrases = [
            n_id for n_id, n_data in self._nodes.items()
            if n_data.get("type") == "phrase"
        ]

        for p_new in new_phrases:
            emb_new = self._phrase_embeddings[p_new]
            for p_exist in existing_phrases:
                if p_new == p_exist:
                    continue
                if p_exist not in self._phrase_embeddings:
                    self._phrase_embeddings[p_exist] = self._embed(p_exist)

                emb_exist = self._phrase_embeddings[p_exist]
                # Cosine similarity between unit vectors is simple dot product
                sim = float(np.dot(emb_new, emb_exist))
                if sim >= self.synonym_threshold:
                    self._add_edge(p_new, p_exist, "synonym", sim)

        self._save()

    def _remove_document_contributions(self, doc_id: str) -> bool:
        """Remove a document's passage node, every edge it produced, and orphaned phrases.

        Returns True if anything was removed.
        """
        had_passage = doc_id in self._nodes
        kept = [
            e for e in self._edges
            if e.get("doc_id") != doc_id and e["source"] != doc_id and e["target"] != doc_id
        ]
        if not had_passage and len(kept) == len(self._edges):
            return False

        self._nodes.pop(doc_id, None)
        self._edges = kept

        # Rebuild adjacency from remaining edges
        self._adj = {node_id: {} for node_id in self._nodes}
        for edge in self._edges:
            s, t, w = edge["source"], edge["target"], float(edge.get("weight", 1.0))
            if s in self._adj and t in self._adj:
                self._adj[s][t] = max(self._adj[s].get(t, 0.0), w)
                self._adj[t][s] = max(self._adj[t].get(s, 0.0), w)

        # Every phrase a document produces is tied to its passage node, so a phrase
        # no passage touches is an orphan, even if a synonym edge still links it to
        # another phrase. Drop orphans and their synonym edges.
        mentioned: set[str] = set()
        for edge in self._edges:
            for a, b in ((edge["source"], edge["target"]), (edge["target"], edge["source"])):
                if self._nodes.get(a, {}).get("type") == "passage":
                    mentioned.add(b)
        orphans = {
            n_id for n_id, n_data in self._nodes.items()
            if n_data.get("type") == "phrase" and n_id not in mentioned
        }
        if orphans:
            self._edges = [
                e for e in self._edges
                if e["source"] not in orphans and e["target"] not in orphans
            ]
            for orphan in orphans:
                self._nodes.pop(orphan, None)
                self._adj.pop(orphan, None)
                self._phrase_embeddings.pop(orphan, None)
            for neighbors in self._adj.values():
                for orphan in orphans:
                    neighbors.pop(orphan, None)
        return True

    async def delete_document(self, doc_id: str) -> None:
        """Remove a document passage node and everything it contributed to the graph."""
        if self._remove_document_contributions(doc_id):
            self._save()

    # --------------------------------------------------------------------------
    # Personalized PageRank (PPR) Diffusion
    # --------------------------------------------------------------------------

    def run_ppr(
        self,
        seed_nodes: list[str] | dict[str, float],
        alpha: float = 0.85,
    ) -> dict[str, float]:
        """Execute Personalized PageRank power-iteration matrix diffusion."""
        if not self._nodes:
            return {}

        nodes = list(self._nodes.keys())
        node_to_idx = {n: i for i, n in enumerate(nodes)}
        n_count = len(nodes)

        # Build seed vector v_seed
        v_seed = np.zeros(n_count, dtype=np.float64)
        if isinstance(seed_nodes, list):
            valid_seeds = [s for s in seed_nodes if s in node_to_idx]
            if not valid_seeds:
                # Fallback to uniform distribution over all phrase or passage nodes
                v_seed.fill(1.0 / n_count)
            else:
                for s in valid_seeds:
                    v_seed[node_to_idx[s]] = 1.0 / len(valid_seeds)
        elif isinstance(seed_nodes, dict):
            total_w = sum(seed_nodes.get(s, 0.0) for s in seed_nodes if s in node_to_idx)
            if total_w > 0.0:
                for s, w in seed_nodes.items():
                    if s in node_to_idx:
                        v_seed[node_to_idx[s]] = w / total_w
            else:
                v_seed.fill(1.0 / n_count)

        # Build column-stochastic transition matrix M
        # M[v, u] = transition probability from u to v
        M = np.zeros((n_count, n_count), dtype=np.float64)
        for u, neighbors in self._adj.items():
            if u not in node_to_idx:
                continue
            u_idx = node_to_idx[u]
            col_sum = sum(neighbors.values())
            if col_sum > 0.0:
                for v, weight in neighbors.items():
                    if v in node_to_idx:
                        v_idx = node_to_idx[v]
                        M[v_idx, u_idx] = weight / col_sum

        # Power iteration
        p = np.copy(v_seed)
        for _ in range(self.max_ppr_iterations):
            Mp = M @ p
            # Account for dangling node mass leakage
            leak = 1.0 - float(np.sum(Mp))
            p_next = alpha * Mp + (1.0 - alpha + alpha * leak) * v_seed

            diff = float(np.max(np.abs(p_next - p)))
            p = p_next
            if diff < self.ppr_convergence_tol:
                break

        return {nodes[i]: float(p[i]) for i in range(n_count)}

    # --------------------------------------------------------------------------
    # Path Tracing & Associative Bridges
    # --------------------------------------------------------------------------

    def find_shortest_path_from_seeds(
        self,
        seed_nodes: list[str],
        target: str,
    ) -> list[str]:
        """Find the shortest graph path from any active seed entity to target."""
        valid_seeds = [s for s in seed_nodes if s in self._nodes]
        if not valid_seeds or target not in self._nodes:
            return []

        if target in valid_seeds:
            return [target]

        queue: deque[str] = deque(valid_seeds)
        parent: dict[str, Optional[str]] = {s: None for s in valid_seeds}
        found = False

        while queue:
            curr = queue.popleft()
            if curr == target:
                found = True
                break

            for neighbor in self._adj.get(curr, {}):
                if neighbor not in parent:
                    parent[neighbor] = curr
                    queue.append(neighbor)
                    if neighbor == target:
                        found = True
                        break
            if found:
                break

        if not found or target not in parent:
            return []

        path = []
        curr_node: Optional[str] = target
        while curr_node is not None:
            path.append(curr_node)
            curr_node = parent[curr_node]
        path.reverse()
        return path

    # --------------------------------------------------------------------------
    # Query Retrieval
    # --------------------------------------------------------------------------

    def _extract_seed_nodes(self, raw_query: str) -> list[str]:
        """Parse user query to identify seed entity phrase nodes in the graph."""
        clean_q = raw_query.strip().lower()
        if not clean_q or not self._nodes:
            return []

        # 1. Exact or substring match against existing phrase nodes
        exact_matches: list[str] = []
        for n_id, n_data in self._nodes.items():
            if n_data.get("type") == "phrase":
                # Check whole word match or phrase substring
                phrase_lower = n_id.lower()
                pattern = rf"\b{re.escape(phrase_lower)}\b"
                if re.search(pattern, clean_q):
                    exact_matches.append(n_id)

        if exact_matches:
            return exact_matches

        # 2. Semantic embedding similarity against phrase nodes
        q_emb = self._embed(raw_query)
        candidates: list[tuple[float, str]] = []
        for n_id, n_data in self._nodes.items():
            if n_data.get("type") == "phrase":
                if n_id not in self._phrase_embeddings:
                    self._phrase_embeddings[n_id] = self._embed(n_id)
                sim = float(np.dot(q_emb, self._phrase_embeddings[n_id]))
                if sim >= 0.5:
                    candidates.append((sim, n_id))

        if candidates:
            candidates.sort(key=lambda x: x[0], reverse=True)
            return [c[1] for c in candidates[:3]]

        # 3. Token overlap fallback
        q_tokens = set(re.findall(r"\w+", clean_q))
        token_matches: list[tuple[int, str]] = []
        for n_id, n_data in self._nodes.items():
            if n_data.get("type") == "phrase":
                p_tokens = set(re.findall(r"\w+", n_id.lower()))
                overlap = len(q_tokens & p_tokens)
                if overlap > 0:
                    token_matches.append((overlap, n_id))

        if token_matches:
            token_matches.sort(key=lambda x: x[0], reverse=True)
            return [m[1] for m in token_matches[:3]]

        return []

    async def query(self, request: QueryRequest) -> QueryResponse:
        """Execute associative retrieval query via Personalized PageRank diffusion."""
        start_time = time.perf_counter()

        if not self._nodes:
            return QueryResponse(matches=[], associative_bridges=[], query_time_ms=0.0)

        seed_nodes = self._extract_seed_nodes(request.query)
        ppr_scores = self.run_ppr(seed_nodes, alpha=self.damping_factor)

        # Filter only passage nodes
        passage_items: list[tuple[str, float]] = []
        for n_id, score in ppr_scores.items():
            node_data = self._nodes.get(n_id, {})
            if node_data.get("type") == "passage" and score > 0.0:
                if request.domain_filter and node_data.get("domain") != request.domain_filter:
                    continue
                passage_items.append((n_id, score))

        # Sort passage nodes by diffused PPR score descending
        passage_items.sort(key=lambda x: x[1], reverse=True)

        matches: list[SearchMatch] = []
        associative_bridges: list[dict[str, Any]] = []

        for p_id, score in passage_items[: request.top_k]:
            n_data = self._nodes[p_id]
            path = self.find_shortest_path_from_seeds(seed_nodes, p_id)
            hops = max(1, len(path) - 1) if path else 1

            match = SearchMatch(
                document_id=p_id,
                title=n_data.get("title", p_id),
                score=round(score, 6),
                snippet=n_data.get("snippet", ""),
                hop_count=hops,
                path=path,
            )
            matches.append(match)

            # Record associative bridges for multi-hop discoveries (hops >= 2)
            if hops >= 2 and path:
                associative_bridges.append({
                    "source": path[0],
                    "target": p_id,
                    "target_title": n_data.get("title", p_id),
                    "path": path,
                    "hops": hops,
                    "score": round(score, 6),
                })

        query_time = (time.perf_counter() - start_time) * 1000.0

        return QueryResponse(
            matches=matches,
            associative_bridges=associative_bridges,
            query_time_ms=round(query_time, 2),
        )

    async def query_by_text(self, text: str, mode: str = "associative") -> list[SearchMatch]:
        """Convenience method to query by raw text and return list of matches."""
        response = await self.query(QueryRequest(query=text, mode=mode))
        return response.matches
