# AI-Native Personal Knowledge Base (PKB) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a production-grade, AI-native Personal Knowledge Base with CQRS decoupling, Markdown AST parsing, SQLite sync ledger, HippoRAG 2 Personalized PageRank & hybrid vector/BM25 projections, FastMCP server, local dashboard, and Socratic agent skills.

**Architecture:** Plain Markdown notes in an Obsidian-compatible vault act as the canonical Write model. An embedded SQLite sync ledger tracks file hashes and modification times to trigger incremental indexing into disposable Read projections (HippoRAG 2 PPR graph + SQLite FTS5/Vector hybrid). The system exposes FastMCP tools and Agent Skills to Claude, Antigravity, and local LLMs with disaster-recovery rebuild capabilities.

**Tech Stack:** Python 3.14, uv, FastMCP, Pydantic v2, SQLite (FTS5), NumPy/SciPy (Personalized PageRank matrix diffusion), FastEmbed / Sentence-Transformers (local embeddings), Click/Typer (CLI), FastAPI / Uvicorn (local dashboard).

## Global Constraints

- Canonical data must reside in plain-text Markdown files with YAML frontmatter; no external DB lock-in.
- Projections must be 100% disposable and rebuildable from Markdown files via `pkb rebuild-projection`.
- FastMCP server must support standard MCP protocol over both `stdio` and streamable SSE/HTTP.
- Follow TDD: every task must write failing tests, run them, implement minimal code, verify passing tests, and commit.
- Every git checkpoint must be committed cleanly.

---

### Task 1: Project Scaffolding & Configuration Models

**Files:**
- Create: `pyproject.toml`
- Create: `src/pkb/__init__.py`
- Create: `src/pkb/config.py`
- Create: `src/pkb/models.py`
- Test: `tests/unit/test_config.py`

**Interfaces:**
- Consumes: Environment variables (`PKB_VAULT_PATH`, `PKB_EMBEDDING_MODEL`, `PKB_LLM_PROVIDER`)
- Produces: `PKBConfig`, `ParsedDocument`, `FrontmatterModel`, `QueryResult`, `SearchMatch`, `FlashcardDraft`, `LintIssue`

- [ ] **Step 1: Write failing test for config and models**

```python
# tests/unit/test_config.py
from pathlib import Path
from pkb.config import PKBConfig
from pkb.models import FrontmatterModel, ParsedDocument, SearchMatch

def test_default_config(tmp_path: Path):
    cfg = PKBConfig(vault_path=tmp_path / "vault")
    assert cfg.vault_path == tmp_path / "vault"
    assert cfg.internal_dir == tmp_path / "vault" / ".pkb"
    assert cfg.embedding_model == "BAAI/bge-small-en-v1.5"

def test_frontmatter_model_validation():
    data = {
        "title": "Attention Mechanism",
        "domain": "programming-ai",
        "tags": ["deep-learning", "transformers"],
        "aliases": ["Self-Attention"]
    }
    fm = FrontmatterModel(**data)
    assert fm.title == "Attention Mechanism"
    assert fm.domain == "programming-ai"
    assert "transformers" in fm.tags

def test_parsed_document_structure(tmp_path: Path):
    doc = ParsedDocument(
        id="30-permanent-zettelkasten/31-programming-ai/attention.md",
        title="Attention Mechanism",
        domain="programming-ai",
        frontmatter=FrontmatterModel(title="Attention Mechanism", domain="programming-ai"),
        content="# Attention Mechanism\nCore concepts...",
        wikilinks=["Softmax", "Transformers"],
        content_hash="abc123hash",
        mtime=1700000000.0
    )
    assert doc.wikilinks == ["Softmax", "Transformers"]
    assert doc.id.startswith("30-permanent")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/unit/test_config.py -v`  
Expected: FAIL with ModuleNotFoundError: No module named 'pkb'

- [ ] **Step 3: Implement pyproject.toml, config.py, and models.py**

Create `pyproject.toml` with dependencies: `fastmcp`, `pydantic>=2.0`, `pydantic-settings`, `fastembed`, `numpy`, `scipy`, `click`, `pytest`, `pytest-asyncio`, `uvicorn`, `fastapi`.  
Create `src/pkb/config.py` with `PKBConfig` defining paths, embedding provider, and projection settings.  
Create `src/pkb/models.py` with Pydantic models for frontmatter, parsed documents, search matches, and flashcards.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/unit/test_config.py -v`  
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml src/pkb/ tests/unit/test_config.py
git commit -m "feat(core): scaffold project, config, and data models"
```

---

### Task 2: Markdown AST & Frontmatter Parser

**Files:**
- Create: `src/pkb/parser.py`
- Test: `tests/unit/test_parser.py`

**Interfaces:**
- Consumes: Raw Markdown strings or file paths
- Produces: `VaultParser.parse_file(path, vault_root) -> ParsedDocument`, `VaultParser.serialize(doc) -> str`, `VaultParser.extract_wikilinks(text) -> list[str]`

- [ ] **Step 1: Write failing test for parser**

```python
# tests/unit/test_parser.py
from pathlib import Path
from pkb.parser import VaultParser

def test_parse_markdown_with_frontmatter(tmp_path: Path):
    note_path = tmp_path / "test_note.md"
    content = """---
title: Active Recall
domain: psychology-philosophy
tags: [learning, memory]
aliases: [Retrieval Practice]
---
# Active Recall

Active recall is closely related to [[Desirable Difficulties]] and [[Spaced Repetition]].
It helps prevent [[Comprehension Debt]].
"""
    note_path.write_text(content, encoding="utf-8")
    
    doc = VaultParser.parse_file(note_path, vault_root=tmp_path)
    assert doc.title == "Active Recall"
    assert doc.domain == "psychology-philosophy"
    assert doc.frontmatter.tags == ["learning", "memory"]
    assert set(doc.wikilinks) == {"Desirable Difficulties", "Spaced Repetition", "Comprehension Debt"}
    assert len(doc.content_hash) == 64

def test_append_critique_block():
    original = "# My Note\nOriginal text here.\n"
    critique = "Consider linking to [[Schema Theory]]."
    updated = VaultParser.append_critique(original, critique)
    assert "## Socratic Critique & Missing Links" in updated
    assert "Consider linking to [[Schema Theory]]." in updated
    assert "Original text here." in updated
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/unit/test_parser.py -v`  
Expected: FAIL with ImportError: cannot import name 'VaultParser'

- [ ] **Step 3: Implement VaultParser in src/pkb/parser.py**

Implement regex/YAML-based extraction of frontmatter, SHA-256 calculation, `[[wikilink]]` extraction (supporting `[[Note Name]]` and `[[Note Name|Alias]]`), and safe non-destructive critique appending.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/unit/test_parser.py -v`  
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/pkb/parser.py tests/unit/test_parser.py
git commit -m "feat(parser): add Markdown AST, frontmatter, and wikilink parser"
```

---

### Task 3: SQLite Sync Ledger & Change Tracker

**Files:**
- Create: `src/pkb/sync_ledger.py`
- Test: `tests/unit/test_sync_ledger.py`

**Interfaces:**
- Consumes: Vault path, `ParsedDocument` instances
- Produces: `SyncLedger.scan_and_diff(vault_root) -> (added, modified, deleted)`, `SyncLedger.record_sync(doc_id, hash, mtime)`, `SyncLedger.get_stats()`

- [ ] **Step 1: Write failing test for sync ledger**

```python
# tests/unit/test_sync_ledger.py
from pathlib import Path
from pkb.sync_ledger import SyncLedger
from pkb.parser import VaultParser

def test_sync_ledger_lifecycle(tmp_path: Path):
    db_path = tmp_path / "sync_ledger.db"
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    
    ledger = SyncLedger(db_path)
    
    # 1. Add file
    note1 = vault_dir / "note1.md"
    note1.write_text("# Note 1\nContent 1", encoding="utf-8")
    
    added, modified, deleted = ledger.scan_and_diff(vault_dir)
    assert len(added) == 1
    assert added[0].id == "note1.md"
    assert len(modified) == 0
    assert len(deleted) == 0
    
    # Record sync
    ledger.record_sync(added[0])
    
    # Second scan: no changes
    added, modified, deleted = ledger.scan_and_diff(vault_dir)
    assert len(added) == 0 and len(modified) == 0 and len(deleted) == 0
    
    # 2. Modify file
    note1.write_text("# Note 1\nModified content", encoding="utf-8")
    added, modified, deleted = ledger.scan_and_diff(vault_dir)
    assert len(modified) == 1
    ledger.record_sync(modified[0])
    
    # 3. Delete file
    note1.unlink()
    added, modified, deleted = ledger.scan_and_diff(vault_dir)
    assert len(deleted) == 1
    assert deleted[0] == "note1.md"
    ledger.record_delete(deleted[0])
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/unit/test_sync_ledger.py -v`  
Expected: FAIL with ImportError: cannot import name 'SyncLedger'

- [ ] **Step 3: Implement SyncLedger in src/pkb/sync_ledger.py**

Implement SQLite storage tracking relative paths, SHA-256 hashes, modification timestamps, projection sync versions, and vault statistics.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/unit/test_sync_ledger.py -v`  
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/pkb/sync_ledger.py tests/unit/test_sync_ledger.py
git commit -m "feat(ledger): add SQLite change tracker and incremental scanner"
```

---

### Task 4: Hybrid Baseline Projection (BM25 FTS5 + Vector Embeddings + RRF)

**Files:**
- Create: `src/pkb/projections/base.py`
- Create: `src/pkb/projections/hybrid_baseline.py`
- Test: `tests/unit/test_hybrid_baseline.py`

**Interfaces:**
- Consumes: `ParsedDocument`, `QueryRequest`
- Produces: `HybridBaselineProjection` implementing `IProjectionEngine` with `index_document`, `delete_document`, `query`, `clear`

- [ ] **Step 1: Write failing test for Hybrid Baseline Projection**

```python
# tests/unit/test_hybrid_baseline.py
import pytest
from pathlib import Path
from pkb.models import ParsedDocument, FrontmatterModel, QueryRequest
from pkb.projections.hybrid_baseline import HybridBaselineProjection

@pytest.mark.asyncio
async def test_hybrid_baseline_search(tmp_path: Path):
    db_path = tmp_path / "hybrid.db"
    projection = HybridBaselineProjection(db_path, use_mock_embeddings=True)
    await projection.init()
    
    doc1 = ParsedDocument(
        id="notes/attention.md",
        title="Attention Mechanism",
        domain="programming-ai",
        frontmatter=FrontmatterModel(title="Attention Mechanism", domain="programming-ai"),
        content="Softmax attention computes alignment weights over key vectors.",
        wikilinks=["Transformers"],
        content_hash="h1",
        mtime=1.0
    )
    doc2 = ParsedDocument(
        id="notes/desirable_difficulties.md",
        title="Desirable Difficulties",
        domain="psychology-philosophy",
        frontmatter=FrontmatterModel(title="Desirable Difficulties", domain="psychology-philosophy"),
        content="Bjork's desirable difficulties show effortful retrieval builds long-term storage strength.",
        wikilinks=["Active Recall"],
        content_hash="h2",
        mtime=1.0
    )
    
    await projection.index_document(doc1)
    await projection.index_document(doc2)
    
    # Exact keyword query (BM25)
    res_bm25 = await projection.query(QueryRequest(query="Softmax alignment key", mode="exact"))
    assert len(res_bm25.matches) > 0
    assert res_bm25.matches[0].document_id == "notes/attention.md"
    
    # Hybrid query
    res_hybrid = await projection.query(QueryRequest(query="effortful retrieval Bjork", mode="hybrid"))
    assert len(res_hybrid.matches) > 0
    assert res_hybrid.matches[0].document_id == "notes/desirable_difficulties.md"
    
    await projection.clear()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/unit/test_hybrid_baseline.py -v`  
Expected: FAIL with ModuleNotFoundError: No module named 'pkb.projections'

- [ ] **Step 3: Implement IProjectionEngine and HybridBaselineProjection**

Implement `src/pkb/projections/base.py` defining the interface.  
Implement `src/pkb/projections/hybrid_baseline.py` using SQLite FTS5 for BM25 and vector similarity scoring with Reciprocal Rank Fusion (RRF).

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/unit/test_hybrid_baseline.py -v`  
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/pkb/projections/ tests/unit/test_hybrid_baseline.py
git commit -m "feat(projections): implement pluggable IProjectionEngine and Hybrid Baseline"
```

---

### Task 5: Primary Engine: HippoRAG 2 (Triples, Synonyms & Personalized PageRank)

**Files:**
- Create: `src/pkb/projections/hipporag.py`
- Test: `tests/unit/test_hipporag.py`

**Interfaces:**
- Consumes: `ParsedDocument`, `IEmbeddingModel`, Open-KG triples
- Produces: `HippoRAGProjection` with `index_document`, `run_ppr(seed_nodes, alpha=0.85)`, `query(mode="associative")`

- [ ] **Step 1: Write failing test for HippoRAG 2 and PPR diffusion**

```python
# tests/unit/test_hipporag.py
import pytest
from pathlib import Path
from pkb.models import ParsedDocument, FrontmatterModel, QueryRequest
from pkb.projections.hipporag import HippoRAGProjection

@pytest.mark.asyncio
async def test_hipporag_associative_diffusion(tmp_path: Path):
    graph_store = tmp_path / "hipporag_graph.json"
    projection = HippoRAGProjection(graph_store, use_mock_extractor=True)
    await projection.init()
    
    # Note A: FlashAttention connects to Softmax Bottleneck
    docA = ParsedDocument(
        id="notes/flash_attention.md",
        title="FlashAttention",
        domain="programming-ai",
        frontmatter=FrontmatterModel(title="FlashAttention", domain="programming-ai"),
        content="FlashAttention tiles matrix multiplication to circumvent IO bandwidth bottlenecks in Standard Attention.",
        wikilinks=["Standard Attention", "IO Bandwidth"],
        content_hash="ha",
        mtime=1.0
    )
    # Note B: Standard Attention connects to Working Memory Bottleneck analogy
    docB = ParsedDocument(
        id="notes/attention_psychology.md",
        title="Cognitive Load Bottleneck",
        domain="psychology-philosophy",
        frontmatter=FrontmatterModel(title="Cognitive Load Bottleneck", domain="psychology-philosophy"),
        content="Working memory bottleneck restricts chunk processing capacity similar to hardware IO bandwidth.",
        wikilinks=["Working Memory", "IO Bandwidth"],
        content_hash="hb",
        mtime=1.0
    )
    
    await projection.index_document(docA)
    await projection.index_document(docB)
    
    # Query for FlashAttention should diffuse across IO Bandwidth to discover Cognitive Load Bottleneck
    response = await projection.query(QueryRequest(query="FlashAttention hardware limits", mode="associative", top_k=5))
    
    matched_ids = [m.document_id for m in response.matches]
    assert "notes/flash_attention.md" in matched_ids
    # Multi-hop associative bridge discovered via PPR:
    assert "notes/attention_psychology.md" in matched_ids
    assert len(response.associative_bridges) > 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/unit/test_hipporag.py -v`  
Expected: FAIL with ModuleNotFoundError: cannot import 'HippoRAGProjection'

- [ ] **Step 3: Implement HippoRAG 2 engine in src/pkb/projections/hipporag.py**

1. Triple extraction abstraction (mock/regex for fast tests, configurable LLM prompt for live runtime).  
2. Graph builder with entity phrase nodes, synonym bridges (cosine similarity $> \tau$), and passage nodes.  
3. Personalized PageRank power-iteration matrix diffusion using NumPy/SciPy:
   $$p_{t+1} = \alpha M p_t + (1 - \alpha) v_{seed}$$
4. Path tracer extracting 2-to-4 hop associative paths between seed concepts and bridged concepts.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/unit/test_hipporag.py -v`  
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/pkb/projections/hipporag.py tests/unit/test_hipporag.py
git commit -m "feat(hipporag): implement HippoRAG 2 PPR associative retrieval"
```

---

### Task 6: Migration & Disaster Recovery Rebuild Engine

**Files:**
- Create: `src/pkb/migration.py`
- Test: `tests/unit/test_migration.py`

**Interfaces:**
- Consumes: Vault directory, `SyncLedger`, active projections
- Produces: `MigrationEngine.rebuild_projection(name)`, `MigrationEngine.full_rebuild()`, `MigrationEngine.validate_vault()`

- [ ] **Step 1: Write failing test for disaster recovery rebuild**

```python
# tests/unit/test_migration.py
import pytest
from pathlib import Path
from pkb.sync_ledger import SyncLedger
from pkb.projections.hybrid_baseline import HybridBaselineProjection
from pkb.migration import MigrationEngine

@pytest.mark.asyncio
async def test_rebuild_projection_after_corruption(tmp_path: Path):
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    note = vault_dir / "test.md"
    note.write_text("---\ntitle: Concept A\ndomain: programming-ai\n---\n# Concept A\nCrucial note.", encoding="utf-8")
    
    ledger = SyncLedger(tmp_path / "ledger.db")
    proj_db = tmp_path / "proj.db"
    projection = HybridBaselineProjection(proj_db, use_mock_embeddings=True)
    await projection.init()
    
    migrator = MigrationEngine(vault_root=vault_dir, ledger=ledger, projections={"hybrid": projection})
    await migrator.sync_all()
    
    # Verify initial index
    res = await projection.query_by_text("Crucial")
    assert len(res) == 1
    
    # Simulate disaster: drop projection DB completely
    proj_db.unlink()
    projection = HybridBaselineProjection(proj_db, use_mock_embeddings=True)
    await projection.init()
    migrator.projections["hybrid"] = projection
    
    # Rebuild from canonical Markdown
    rebuilt_count = await migrator.rebuild_projection("hybrid")
    assert rebuilt_count == 1
    
    res_rebuilt = await projection.query_by_text("Crucial")
    assert len(res_rebuilt) == 1
    assert res_rebuilt[0].title == "Concept A"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/unit/test_migration.py -v`  
Expected: FAIL with ImportError: cannot import name 'MigrationEngine'

- [ ] **Step 3: Implement MigrationEngine in src/pkb/migration.py**

Implement full vault rescan, projection clearing, and re-projection loops. Add frontmatter schema validator to check for missing required fields (`title`, `domain`).

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/unit/test_migration.py -v`  
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/pkb/migration.py tests/unit/test_migration.py
git commit -m "feat(migration): implement zero-data-loss projection rebuild engine"
```

---

### Task 7: FastMCP Server & Socratic Tool Suite

**Files:**
- Create: `src/pkb/mcp_server.py`
- Test: `tests/unit/test_mcp_server.py`

**Interfaces:**
- Consumes: FastMCP, MigrationEngine, Projections
- Produces: MCP tools (`pkb_search`, `pkb_bridge_concept`, `pkb_get_note`, `pkb_create_scratchpad`, `pkb_append_critique`, `pkb_lint_vault`, `pkb_stage_flashcards`)

- [ ] **Step 1: Write failing test for MCP server tools**

```python
# tests/unit/test_mcp_server.py
import pytest
from pathlib import Path
from pkb.mcp_server import create_pkb_mcp_server

@pytest.mark.asyncio
async def test_mcp_tools_registration(tmp_path: Path):
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    (vault_dir / "20-scratchpad-pretests").mkdir()
    
    server = create_pkb_mcp_server(vault_path=vault_dir, mock_projections=True)
    tool_names = [tool.name for tool in server.list_tools()]
    
    assert "pkb_search" in tool_names
    assert "pkb_bridge_concept" in tool_names
    assert "pkb_get_note" in tool_names
    assert "pkb_create_scratchpad" in tool_names
    assert "pkb_append_critique" in tool_names
    assert "pkb_lint_vault" in tool_names
    assert "pkb_stage_flashcards" in tool_names
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/unit/test_mcp_server.py -v`  
Expected: FAIL with ImportError: cannot import name 'create_pkb_mcp_server'

- [ ] **Step 3: Implement FastMCP server in src/pkb/mcp_server.py**

Register all tools using `@mcp.tool()` decorators. Ensure `pkb_append_critique` never touches primary note text, and `pkb_create_scratchpad` formats hypotheses according to the Wharton pretesting rules.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/unit/test_mcp_server.py -v`  
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/pkb/mcp_server.py tests/unit/test_mcp_server.py
git commit -m "feat(mcp): implement FastMCP server with Socratic cognitive tools"
```

---

### Task 8: CLI Tooling & Local Web Dashboard

**Files:**
- Create: `src/pkb/cli.py`
- Create: `src/pkb/dashboard.py`
- Test: `tests/unit/test_cli.py`

**Interfaces:**
- Consumes: Click/Typer, FastAPI, Uvicorn
- Produces: CLI commands (`pkb status`, `pkb index`, `pkb rebuild-projection`, `pkb lint`, `pkb serve`) and dashboard endpoints (`/api/status`, `/api/graph`, `/api/flashcards`)

- [ ] **Step 1: Write failing test for CLI**

```python
# tests/unit/test_cli.py
from click.testing import CliRunner
from pkb.cli import cli

def test_cli_status():
    runner = CliRunner()
    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert "status" in result.output
    assert "index" in result.output
    assert "rebuild-projection" in result.output
    assert "serve" in result.output
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/unit/test_cli.py -v`  
Expected: FAIL with ModuleNotFoundError: No module named 'pkb.cli'

- [ ] **Step 3: Implement CLI in src/pkb/cli.py and Dashboard in src/pkb/dashboard.py**

Implement Click CLI with subcommands.  
Implement FastAPI app with endpoints for graph visualization (returning nodes/edges for Cytoscape), flashcard staging approval, and sync status.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/unit/test_cli.py -v`  
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/pkb/cli.py src/pkb/dashboard.py tests/unit/test_cli.py
git commit -m "feat(cli): add pkb command-line tool and local dashboard endpoints"
```

---

### Task 9: Vault Topology Scaffolding, Agent Skills & Pedagogical Contracts

**Files:**
- Create: `learning-vault/AGENTS.md`
- Create: `learning-vault/CLAUDE.md`
- Create: `learning-vault/00-index/00-start-here.md`
- Create: `learning-vault/00-index/index.md`
- Create: `learning-vault/00-index/log.md`
- Create: `.agents/skills/bridge-concept/SKILL.md`
- Create: `.agents/skills/contrasting-cases/SKILL.md`
- Create: `.agents/skills/argument-map-audit/SKILL.md`
- Create: `.agents/skills/language-i-plus-1/SKILL.md`
- Test: `tests/integration/test_vault_scaffold.py`

**Interfaces:**
- Consumes: Vault directory topology and Agent Skills specifications
- Produces: Complete working vault folder structure and portable skills for Claude Code and Antigravity

- [ ] **Step 1: Write failing test for vault scaffold and skill loading**

```python
# tests/integration/test_vault_scaffold.py
from pathlib import Path

def test_vault_structure_exists():
    vault = Path("learning-vault")
    assert (vault / "AGENTS.md").exists()
    assert (vault / "CLAUDE.md").exists()
    assert (vault / "00-index" / "00-start-here.md").exists()
    assert (vault / "10-raw-sources").exists()
    assert (vault / "20-scratchpad-pretests").exists()
    assert (vault / "30-permanent-zettelkasten" / "31-programming-ai").exists()
    assert (vault / "30-permanent-zettelkasten" / "32-psychology-philosophy").exists()
    assert (vault / "30-permanent-zettelkasten" / "33-languages").exists()
    assert (vault / "40-syntheses-and-reviews").exists()

def test_skills_exist():
    skills_dir = Path(".agents/skills")
    assert (skills_dir / "bridge-concept" / "SKILL.md").exists()
    assert (skills_dir / "contrasting-cases" / "SKILL.md").exists()
    assert (skills_dir / "argument-map-audit" / "SKILL.md").exists()
    assert (skills_dir / "language-i-plus-1" / "SKILL.md").exists()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/integration/test_vault_scaffold.py -v`  
Expected: FAIL

- [ ] **Step 3: Scaffold vault folders, files, AGENTS.md, CLAUDE.md, and skills**

Write the complete pedagogical contracts and `SKILL.md` bundles with exact instructions for:
- Contrasting Cases pretesting
- Structure-Mapping analogies
- CAAM argument map audits
- Language $i+1$ generation

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/integration/test_vault_scaffold.py -v`  
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add learning-vault/ .agents/skills/ tests/integration/test_vault_scaffold.py
git commit -m "feat(scaffold): initialize canonical vault topology, AGENTS.md, and skills"
```

---

### Task 10: End-to-End Integration & Disaster Recovery Verification

**Files:**
- Create: `tests/integration/test_end_to_end.py`

**Interfaces:**
- Consumes: All PKB components (Parser, Ledger, Projections, MCP, CLI)
- Produces: Verified end-to-end learning workflow and disaster recovery guarantee

- [ ] **Step 1: Write comprehensive end-to-end test**

```python
# tests/integration/test_end_to_end.py
import pytest
from pathlib import Path
from click.testing import CliRunner
from pkb.cli import cli
from pkb.mcp_server import create_pkb_mcp_server

@pytest.mark.asyncio
async def test_full_lifecycle_and_disaster_recovery(tmp_path: Path):
    vault = tmp_path / "learning-vault"
    vault.mkdir()
    (vault / "00-index").mkdir()
    (vault / "20-scratchpad-pretests").mkdir()
    zettel = vault / "30-permanent-zettelkasten" / "31-programming-ai"
    zettel.mkdir(parents=True)
    
    # 1. User authors a permanent note
    note = zettel / "paxos_consensus.md"
    note.write_text("""---
title: Paxos Consensus
domain: programming-ai
tags: [distributed-systems, consensus]
---
# Paxos Consensus
Paxos guarantees safety under asynchronous network partitions.
Related to [[Two Phase Commit]].
""", encoding="utf-8")
    
    runner = CliRunner()
    # 2. Run pkb index
    res_index = runner.invoke(cli, ["index", "--vault", str(vault)])
    assert res_index.exit_code == 0
    assert "Synced 1 note" in res_index.output
    
    # 3. Query via MCP
    server = create_pkb_mcp_server(vault_path=vault, mock_projections=True)
    # Validate search tool works
    search_res = await server.call_tool("pkb_search", {"query": "Paxos partitions", "mode": "hybrid"})
    assert "Paxos Consensus" in str(search_res)
    
    # 4. Disaster Recovery: delete internal projection cache
    internal_dir = vault / ".pkb"
    import shutil
    if internal_dir.exists():
        shutil.rmtree(internal_dir)
        
    # 5. Run pkb rebuild-projection
    res_rebuild = runner.invoke(cli, ["rebuild-projection", "all", "--vault", str(vault)])
    assert res_rebuild.exit_code == 0
    assert "Rebuilt" in res_rebuild.output
    
    # Verify original note is untouched
    assert note.exists()
    assert "Paxos guarantees safety" in note.read_text(encoding="utf-8")
```

- [ ] **Step 2: Run test to verify it passes**

Run: `uv run pytest tests/integration/test_end_to_end.py -v`  
Expected: PASS

- [ ] **Step 3: Commit**

```bash
git add tests/integration/test_end_to_end.py
git commit -m "test(e2e): verify end-to-end learning lifecycle and disaster recovery"
```

