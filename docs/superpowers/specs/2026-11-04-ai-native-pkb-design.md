# AI-Native Personal Knowledge Base (PKB) Design Specification

**Date:** 2026-11-04  
**Status:** Approved  
**Author:** AI Pair Programming Team  

---

## 1. Executive Summary & Purpose

The **AI-Native Personal Knowledge Base (PKB)** is an augmentation system for human deep learning across three primary domains:
1. **Programming & AI Concepts**: Formal, multi-layer abstractions where preventing "Comprehension Debt" requires runtime execution tracing and Abstraction-of-Thought (AoT) scaffolding.
2. **Psychology & Philosophy**: Dialectical, multi-paradigm reasoning where computer-aided argument mapping (CAAM) and contrasting cases prevent "Prose Illusions".
3. **Language Learning**: Real-time production and implicit competence balanced across Paul Nation's Four Strands, driven by $i+1$ comprehensible input calibrated to the user's Anki FSRS lexicon.

To reconcile rapid AI evolution with long-term human knowledge accumulation, the PKB decouples **Canonical Storage** (local Markdown notes, AST schemas, immutable raw materials) from **Derived Projections** (HippoRAG 2 associative graphs, vector embeddings, BM25 indices). This guarantees **zero data loss**: retrieval models, embeddings, or graph algorithms can be swapped or rebuilt at any time without re-populating primary data.

The system is exposed via the **Model Context Protocol (MCP)** and standardized **Agent Skills**, enabling seamless interaction across Claude Code, Google Antigravity, and local LLMs (Ollama / vLLM).

---

## 2. Core Architectural Pattern: CQRS & Pluggable Projections

```
+-----------------------------------------------------------------------------------+
|                           CANONICAL STORAGE (Write Model)                         |
|                                                                                   |
|   +---------------------------------------------------------------------------+   |
|   | Obsidian-Compatible Markdown Vault (Plain Text + YAML Frontmatter AST)   |   |
|   | 00-index/ | 10-raw-sources/ | 20-scratchpad/ | 30-zettel/ | 40-syntheses/ |   |
|   +---------------------------------------------------------------------------+   |
+------------------------------------------+----------------------------------------+
                                           |
                                [File Change Event / Scan]
                                           v
+-----------------------------------------------------------------------------------+
|                        SYNC LEDGER & CHANGE TRACKER                               |
|                                                                                   |
|   SQLite (sync_ledger.db): tracks (path, content_hash, mtime, last_indexed, state)|
+------------------------------------------+----------------------------------------+
                                           |
                                [Dispatch to Projections]
                                           v
+-----------------------------------------------------------------------------------+
|                    DISPOSABLE READ PROJECTIONS (IProjectionEngine)                |
|                                                                                   |
|  +---------------------------+  +--------------------------+  +----------------+  |
|  |       HippoRAG 2          |  |     Hybrid Baseline      |  | Future Plugins |  |
|  | - Open KG Triples         |  | - SQLite FTS5 (BM25)     |  | - Graphiti KG  |  |
|  | - Dense Synonym Bridges   |  | - Dense Vector Embeddings|  | - LightRAG     |  |
|  | - Personalized PageRank   |  | - Reciprocal Rank Fusion |  |                |  |
|  +---------------------------+  +--------------------------+  +----------------+  |
+------------------------------------------+----------------------------------------+
                                           |
                                [Unified Query Router]
                                           v
+-----------------------------------------------------------------------------------+
|                            INTERFACES & CONSUMERS                                 |
|                                                                                   |
|  +-------------------------+  +-----------------------+  +---------------------+  |
|  | FastMCP Server          |  | Local Web Dashboard   |  | CLI (pkb)           |  |
|  | (Claude/Antigravity/LLM)|  | (Graph Viz & Staging) |  | (Status/Rebuild)    |  |
|  +-------------------------+  +-----------------------+  +---------------------+  |
+-----------------------------------------------------------------------------------+
```

### 2.1 Write Model (Canonical Source of Truth)
- All user knowledge resides in plain UTF-8 Markdown (`.md`) files with validated YAML frontmatter.
- No proprietary database schema or binary format is required to read, inspect, or backup the vault.
- Version control is handled directly via Git.

### 2.2 Read Model (Derived Projections)
- Every index is a disposable projection stored under `.pkb/projections/`.
- Projections implement the `IProjectionEngine` interface:
  ```python
  class IProjectionEngine(ABC):
      @abstractmethod
      async def index_document(self, doc: ParsedDocument) -> None:
          """Incrementally index or update a single document."""
          pass

      @abstractmethod
      async def delete_document(self, doc_id: str) -> None:
          """Remove a document from the projection."""
          pass

      @abstractmethod
      async def query(self, request: QueryRequest) -> QueryResponse:
          """Execute a retrieval query against the projection."""
          pass

      @abstractmethod
      async def clear(self) -> None:
          """Wipe the projection for a fresh rebuild."""
          pass
  ```
- **Disaster Recovery & Zero-Loss Rebuild**: If a projection database corrupts or an algorithm changes, running `pkb rebuild-projection <name>` drops the projection and replays the vault from the canonical Markdown files without touching user notes.

---

## 3. Vault Topology & Cognitive Access Policies

```text
learning-vault/
├── AGENTS.md / CLAUDE.md          # Pedagogical rules & Socratic contracts
├── 00-index/                      # Agent-maintained catalog and log
│   ├── 00-start-here.md           # Master map of concepts & active learning goals
│   ├── index.md                   # Categorized summaries of all notes
│   └── log.md                     # Append-only timeline of pretests, ingests, lints
├── 10-raw-sources/                # Immutable primary sources (articles, PDFs, books)
│   └── assets/                    # Diagrams, images, attachments
├── 20-scratchpad-pretests/        # Human pretests & contrasting-case hypotheses
├── 30-permanent-zettelkasten/     # Human-authored atomic notes & concept/argument maps
│   ├── 31-programming-ai/         # Knowledge-Level Invariants + Symbol-Level Traces
│   ├── 32-psychology-philosophy/  # CAAM Argument Maps (Claims, Co-Premises, Rebuttals)
│   └── 33-languages/              # Grammar hubs, collocation graphs, i+1 journals
├── 40-syntheses-and-reviews/      # AI-generated lint reports, analogy audits, flashcards
└── .pkb/                          # System internal workspace (git-ignored)
    ├── sync_ledger.db             # SQLite sync tracking & file hashes
    └── projections/               # HippoRAG 2 graph stores, PPR matrices, vector DBs
```

### Access Policies:
| Vault Path | Primary Owner | Antigravity / Claude Code Permission | Purpose |
|---|---|---|---|
| `AGENTS.md` / `CLAUDE.md` | Co-Evolved | `read_file` (Allow), `write_file` (Ask) | Pedagogical contract & Socratic rules |
| `00-index/` | AI Agent | `read_file` (Allow), `write_file` (Allow) | Domain catalogs, summaries, audit logs |
| `10-raw-sources/` | Human | `read_file` (Allow), `write_file` (Deny) | Immutable primary reference materials |
| `20-scratchpad-pretests/` | Human | `read_file` (Allow), `write_file` (Ask) | Unassisted hypotheses on contrasting cases |
| `30-permanent-zettelkasten/`| Human | `read_file` (Allow), `write_file` (Ask) | Human-authored permanent notes; AI may only append critique blocks |
| `40-syntheses-and-reviews/` | AI Agent | `read_file` (Allow), `write_file` (Allow) | Linting reports, analogy audits, staged cards |

---

## 4. Retrieval Projections Detail

### 4.1 Primary Engine: HippoRAG 2 (Associative Memory via Personalized PageRank)
- **Triple Extraction**: When a note is updated, an LLM extraction prompt extracts open Knowledge Graph triples: `(Subject, Predicate, Object)`.
- **Synonym Graph Construction**: Phrase nodes are embedded into a dense vector space (using local FastEmbed or configured API). Edges with cosine similarity $> \tau$ are added automatically as synonym bridges, decoupling graph density from LLM token costs.
- **Passage Integration**: Raw note passage nodes are connected directly to their constituent entity nodes.
- **Online Retrieval (150–450 ms)**:
  1. The user query is parsed to identify query entity seed nodes.
  2. **Personalized PageRank (PPR)** diffuses probability mass across multi-hop graph neighborhoods using power-iteration matrix multiplication.
  3. Returns high-scoring 2-, 3-, and 4-hop associative paths bridging prior knowledge to the query target.

### 4.2 Baseline Engine: Hybrid BM25 + Dense Vector
- **BM25**: Implemented via SQLite `FTS5` table over note titles, aliases, headings, and body text.
- **Dense Vector**: Embedding store using FastEmbed (`BAAI/bge-small-en-v1.5` by default) or configured embedding API.
- **Reciprocal Rank Fusion (RRF)**: Merges exact keyword hits with vector semantic similarity for single-hop queries.

### 4.3 Pluggability & Future Projections
- New engines (e.g. Graphiti bi-temporal edges or LightRAG) can be registered in `pkb.config` by implementing `IProjectionEngine`.

---

## 5. Sync Ledger & Migration Engine

### 5.1 SQLite `sync_ledger.db` Schema
```sql
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,               -- Relative path from vault root
    content_hash TEXT NOT NULL,        -- SHA-256 hash of file content
    mtime REAL NOT NULL,               -- Last modified timestamp
    title TEXT,                        -- Note title from frontmatter or filename
    domain TEXT,                       -- Domain category (programming, philosophy, language)
    last_indexed_at REAL,              -- Timestamp of last successful projection
    status TEXT NOT NULL DEFAULT 'synced' -- synced, pending, error
);

CREATE TABLE IF NOT EXISTS projection_status (
    projection_name TEXT NOT NULL,
    document_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    indexed_at REAL NOT NULL,
    PRIMARY KEY (projection_name, document_id)
);
```

### 5.2 Migration & Rebuild Workflows
- `pkb index`: Scans the vault, compares file hashes with `sync_ledger.db`, parses modified files, and updates active projections incrementally.
- `pkb rebuild-projection <name>`: Clears the specified projection store and re-indexes all documents tracked in `sync_ledger.db`.
- `pkb migrate`: Validates and transforms YAML frontmatter across the vault to comply with updated Pydantic schema versions.

---

## 6. FastMCP Server Specification

The server is implemented in Python using FastMCP, supporting both `stdio` and HTTP/SSE transport modes.

### 6.1 Exposed Tools
1. **`pkb_search(query: str, mode: str = "associative", top_k: int = 5) -> SearchResult`**
   - Modes: `"associative"` (HippoRAG 2 PPR), `"exact"` (BM25), `"vector"`, or `"hybrid"` (RRF).
2. **`pkb_bridge_concept(target_concept: str, domain: str) -> BridgeResult`**
   - Analyzes graph paths from existing vault notes to find candidate base domains for Structure-Mapping analogies.
3. **`pkb_get_note(path_or_title: str) -> NoteDetail`**
   - Retrieves note content, YAML frontmatter, backlinks, and outgoing `[[wikilinks]]`.
4. **`pkb_create_scratchpad(title: str, domain: str, hypothesis: str) -> str`**
   - Creates a structured pretest file in `20-scratchpad-pretests/`.
5. **`pkb_append_critique(note_path: str, critique: str) -> str`**
   - Appends a `## Socratic Critique & Missing Links` block to a note without altering user text.
6. **`pkb_lint_vault() -> LintReport`**
   - Checks for orphan notes, unstated co-premises, broken links, and tag inconsistencies.
7. **`pkb_stage_flashcards(source_note: str, cards: list[FlashcardDraft]) -> str`**
   - Stages atomic flashcards into a local review deck for human approval.
8. **`pkb_get_fsrs_due_words(deck_name: str, limit: int = 20) -> list[str]`**
   - Optional AnkiConnect bridge to fetch mature/due vocabulary for $i+1$ comprehensible input generation.

---

## 7. Human UI & Interaction Modes

1. **Obsidian Desktop / Mobile (Primary Daily UI)**:
   - Direct interaction with the Markdown vault.
   - Interactive Graph View, Canvas argument diagrams, Dataview queries, and [[wikilink]] autocomplete.
2. **Local PKB Web Dashboard (`http://localhost:8765`)**:
   - **Associative Graph Visualizer**: Interactive Cytoscape/D3 network graph rendering multi-hop PPR pathways.
   - **Sync & Projection Control Center**: Live view of sync ledger, one-click re-index, and rebuild buttons.
   - **Flashcard Staging Preview**: Web interface to approve, edit, or reject staged Anki flashcards before syncing.
3. **Agent Workflows (Claude Code & Antigravity)**:
   - Guided by `learning-vault/.claude/skills/` (`bridge-concept`, `contrasting-cases`, `argument-map-audit`, `language-i-plus-1`).

---

## 8. Pedagogical Guardrails (`AGENTS.md` / `CLAUDE.md`)

1. **Inverted LLM Wiki Rule**: Agents **must not** draft permanent notes in `30-permanent-zettelkasten/`. The human authors the synthesis; the AI provides critique, links, and indexing.
2. **Phase 1 Pretest & Contrasting Cases**: When introducing a new concept, the agent must surface two contrasting cases and wait for a user hypothesis in `20-scratchpad-pretests/`.
3. **Phase 2 Progressive Scaffolding**: Uses Wharton GPT Tutor / PyPLAS 3-level hints: Level 1 (Invariant hint) $\rightarrow$ Level 2 (Strategy) $\rightarrow$ Level 3 (Error diagnostic).
4. **Domain Enforcements**:
   - *Programming & AI*: Requires Knowledge-Level Invariants ("Why") and Symbol-Level Execution traces ("How").
   - *Psychology & Philosophy*: Audits Argument Maps for unstated co-premises (CAAM Golden Rule).
   - *Language Learning*: Enforces Paul Nation's Four Strands and generates 95%–98% comprehensible input ($i+1$).

---

## 9. Verification & Testing Strategy

- **Unit Tests**:
  - `test_ast_parser.py`: Verifies frontmatter extraction, link parsing, and markdown AST manipulation.
  - `test_sync_ledger.py`: Verifies SHA-256 hash detection, mtime tracking, and change detection.
  - `test_hipporag_ppr.py`: Verifies triple extraction formatting, synonym link thresholding, and Personalized PageRank diffusion.
- **Integration Tests**:
  - `test_projection_pipeline.py`: End-to-end flow from file write $\rightarrow$ ledger update $\rightarrow$ projection index $\rightarrow$ search query.
  - `test_disaster_recovery.py`: Verifies that deleting `.pkb/projections/` and running `pkb rebuild-projection` fully reconstructs all query indices with 100% data fidelity.
  - `test_mcp_tools.py`: Validates FastMCP tool registration, input validation, and execution.

