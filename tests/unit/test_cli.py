"""Unit tests for PKB CLI Tooling & Local Web Dashboard."""

from __future__ import annotations

import json
from pathlib import Path
import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient

from pkb.cli import cli
from pkb.dashboard import create_dashboard_app


@pytest.fixture
def test_vault(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Fixture creating a test vault with sample notes and mock projections enabled."""
    monkeypatch.setenv("PKB_MOCK_PROJECTIONS", "1")
    vault = tmp_path / "vault"
    vault.mkdir()

    note1 = vault / "note1.md"
    note1.write_text(
        "---\ntitle: Attention Mechanism\ndomain: programming-ai\n---\n"
        "# Attention Mechanism\n"
        "Softmax attention computes alignment weights over key vectors. Links to [[Cognitive Load]].",
        encoding="utf-8",
    )

    note2 = vault / "note2.md"
    note2.write_text(
        "---\ntitle: Cognitive Load\ndomain: psychology-philosophy\n---\n"
        "# Cognitive Load\n"
        "Working memory limits human chunk processing. Links to [[Attention Mechanism]].",
        encoding="utf-8",
    )

    return vault


# ==============================================================================
# CLI Group & Help Tests
# ==============================================================================

def test_cli_help():
    """Verify CLI main group options and subcommand registration."""
    runner = CliRunner()
    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert "status" in result.output
    assert "index" in result.output
    assert "rebuild-projection" in result.output
    assert "lint" in result.output
    assert "serve" in result.output


def test_cli_serve_help():
    """Verify pkb serve help displays transport and port flags."""
    runner = CliRunner()
    result = runner.invoke(cli, ["serve", "--help"])
    assert result.exit_code == 0
    assert "--transport" in result.output
    assert "--port" in result.output


# ==============================================================================
# CLI Command Tests: index, status, rebuild-projection, lint
# ==============================================================================

def test_cli_index_and_status(test_vault: Path):
    """Test incremental indexing followed by status reporting."""
    runner = CliRunner()

    # Initial status on unindexed vault
    res_status_empty = runner.invoke(cli, ["--vault", str(test_vault), "status"])
    assert res_status_empty.exit_code == 0
    assert "Total Documents: 0" in res_status_empty.output or "0" in res_status_empty.output

    # Run index command
    res_index = runner.invoke(cli, ["--vault", str(test_vault), "index"])
    assert res_index.exit_code == 0
    assert "added=2" in res_index.output or "added: 2" in res_index.output or "2" in res_index.output

    # Check status again after indexing
    res_status = runner.invoke(cli, ["--vault", str(test_vault), "status"])
    assert res_status.exit_code == 0
    assert "2" in res_status.output
    assert "programming-ai" in res_status.output
    assert "psychology-philosophy" in res_status.output


def test_cli_index_full(test_vault: Path):
    """Test full index scan with --full option."""
    runner = CliRunner()

    # First initial index
    runner.invoke(cli, ["--vault", str(test_vault), "index"])

    # Full index
    res_full = runner.invoke(cli, ["--vault", str(test_vault), "index", "--full"])
    assert res_full.exit_code == 0
    assert "2" in res_full.output


def test_cli_rebuild_projection(test_vault: Path):
    """Test rebuilding individual and all projections."""
    runner = CliRunner()

    # Index first
    runner.invoke(cli, ["--vault", str(test_vault), "index"])

    # Rebuild hybrid
    res_hybrid = runner.invoke(cli, ["--vault", str(test_vault), "rebuild-projection", "hybrid"])
    assert res_hybrid.exit_code == 0
    assert "hybrid" in res_hybrid.output
    assert "2" in res_hybrid.output

    # Rebuild hipporag
    res_hippo = runner.invoke(cli, ["--vault", str(test_vault), "rebuild-projection", "hipporag"])
    assert res_hippo.exit_code == 0
    assert "hipporag" in res_hippo.output
    assert "2" in res_hippo.output

    # Rebuild all
    res_all = runner.invoke(cli, ["--vault", str(test_vault), "rebuild-projection", "all"])
    assert res_all.exit_code == 0
    assert "2" in res_all.output

    # Rebuild invalid projection should fail with non-zero exit code
    res_invalid = runner.invoke(cli, ["--vault", str(test_vault), "rebuild-projection", "nonexistent"])
    assert res_invalid.exit_code != 0


def test_cli_lint_clean_and_dirty(test_vault: Path):
    """Test pkb lint exits with 0 on clean vault and 1 on broken vault."""
    runner = CliRunner()

    # Clean vault lint
    res_clean = runner.invoke(cli, ["--vault", str(test_vault), "lint"])
    assert res_clean.exit_code == 0
    assert "clean" in res_clean.output.lower() or "0" in res_clean.output

    # Add a file with broken link and missing domain
    bad_file = test_vault / "broken.md"
    bad_file.write_text(
        "---\ntitle: Broken Note\n---\n# Broken\nLinks to [[NonExistentDestination]].",
        encoding="utf-8",
    )

    res_dirty = runner.invoke(cli, ["--vault", str(test_vault), "lint"])
    assert res_dirty.exit_code == 1
    assert "Broken Note" in res_dirty.output or "NonExistentDestination" in res_dirty.output or "domain" in res_dirty.output


# ==============================================================================
# Dashboard API Tests (FastAPI TestClient)
# ==============================================================================

def test_dashboard_api_status(test_vault: Path):
    """Test GET /api/status returns ledger metrics and projection status."""
    runner = CliRunner()
    runner.invoke(cli, ["--vault", str(test_vault), "index"])

    app = create_dashboard_app(vault_path=test_vault)
    client = TestClient(app)

    response = client.get("/api/status")
    assert response.status_code == 200
    data = response.json()
    assert "vault_path" in data
    assert data["total_documents"] == 2
    assert data["synced_documents"] == 2
    assert "domains" in data
    assert "projection_status" in data


def test_dashboard_api_graph(test_vault: Path):
    """Test GET /api/graph returns nodes and edges formatted for Cytoscape and D3."""
    runner = CliRunner()
    runner.invoke(cli, ["--vault", str(test_vault), "index"])

    app = create_dashboard_app(vault_path=test_vault)
    client = TestClient(app)

    response = client.get("/api/graph")
    assert response.status_code == 200
    data = response.json()

    # Must contain nodes and edges / links
    assert "nodes" in data
    assert "edges" in data
    assert len(data["nodes"]) > 0
    assert len(data["edges"]) > 0

    # Cytoscape elements structure
    assert "elements" in data
    assert "nodes" in data["elements"]
    assert "edges" in data["elements"]

    node_ids = [n["id"] for n in data["nodes"]]
    assert "note1.md" in node_ids or "Attention Mechanism" in node_ids


def test_dashboard_api_flashcards_and_approval(test_vault: Path):
    """Test GET /api/flashcards and POST /api/flashcards/{id}/approve."""
    internal_dir = test_vault / ".pkb"
    internal_dir.mkdir(parents=True, exist_ok=True)
    staging_file = internal_dir / "staged_flashcards.json"

    staged_cards = [
        {
            "id": "card-test-1",
            "front": "What does softmax attention compute?",
            "back": "Alignment weights over key vectors.",
            "card_type": "recognition",
            "source_note": "note1.md",
            "status": "pending_review",
            "created_at": 1700000000.0,
        },
        {
            "id": "card-test-2",
            "front": "What limits chunk processing?",
            "back": "Working memory bottleneck.",
            "card_type": "concept",
            "source_note": "note2.md",
            "status": "pending_review",
            "created_at": 1700000001.0,
        },
    ]
    staging_file.write_text(json.dumps(staged_cards), encoding="utf-8")

    app = create_dashboard_app(vault_path=test_vault)
    client = TestClient(app)

    # 1. Fetch flashcards
    response = client.get("/api/flashcards")
    assert response.status_code == 200
    cards = response.json()
    assert isinstance(cards, list)
    assert len(cards) == 2
    assert cards[0]["id"] == "card-test-1"

    # 2. Approve card-test-1
    res_approve = client.post("/api/flashcards/card-test-1/approve")
    assert res_approve.status_code == 200
    approve_data = res_approve.json()
    assert approve_data["status"] == "approved"
    assert approve_data["card_id"] == "card-test-1"

    # Verify staging file was updated
    updated_cards = json.loads(staging_file.read_text(encoding="utf-8"))
    approved_card = next(c for c in updated_cards if c["id"] == "card-test-1")
    assert approved_card["status"] == "approved"

    # 3. Approve nonexistent card returns 404
    res_404 = client.post("/api/flashcards/nonexistent-card/approve")
    assert res_404.status_code == 404


def test_dashboard_index_html_view(test_vault: Path):
    """Test GET / returns lightweight single-page HTML UI."""
    app = create_dashboard_app(vault_path=test_vault)
    client = TestClient(app)

    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers.get("content-type", "")
    html = response.text
    assert "Concept map" in html and "/api/concept-map" in html and "/api/timeline" in html
    assert 'href="/flashcards"' in html

    flashcards = client.get("/flashcards")
    assert flashcards.status_code == 200 and "flashcard" in flashcards.text.lower()


def test_dashboard_concept_map_api(test_vault: Path):
    """The concept map API returns nodes with levels and refuses non-commit ids for `at`."""
    (test_vault / "30-concepts").mkdir(exist_ok=True)
    (test_vault / "30-concepts" / "docker.md").write_text(
        "---\ntitle: Docker\nlevel: 2\n---\n# Docker\n", encoding="utf-8")
    client = TestClient(create_dashboard_app(vault_path=test_vault))
    data = client.get("/api/concept-map").json()
    docker = next(n for n in data["nodes"] if n["id"] == "docker")
    assert docker["level"] == 2 and docker["frontier"] is False
    assert data["summary"]["by_level"]["remember"] == 1
    assert client.get("/api/concept-map", params={"at": "--output=x"}).status_code == 400
    assert client.get("/api/timeline").json() == []          # not its own git repo


def test_resolve_vault_path_precedence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """--vault wins, then PKB_VAULT_PATH, then CLAUDE_PROJECT_DIR (set by Claude Code for MCP servers), then cwd."""
    from pkb.cli import _resolve_vault_path

    explicit, pkb_env, claude_env, cwd = (tmp_path / n for n in ("explicit", "pkb", "claude", "cwd"))
    for d in (explicit, pkb_env, claude_env, cwd):
        d.mkdir()
    monkeypatch.chdir(cwd)
    monkeypatch.delenv("PKB_VAULT_PATH", raising=False)
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)

    assert _resolve_vault_path(None) == cwd.resolve()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(claude_env))
    assert _resolve_vault_path(None) == claude_env.resolve()
    monkeypatch.setenv("PKB_VAULT_PATH", str(pkb_env))
    assert _resolve_vault_path(None) == pkb_env.resolve()
    assert _resolve_vault_path(str(explicit)) == explicit.resolve()


def test_cli_init_creates_vault_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """pkb init copies the template into a new folder and makes it its own git repository."""
    import shutil
    import subprocess

    for var, val in {
        "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.com",
    }.items():
        monkeypatch.setenv(var, val)

    target = tmp_path / "my-vault"
    result = CliRunner().invoke(cli, ["init", str(target)])
    assert result.exit_code == 0, result.output

    for rel in ["AGENTS.md", "CLAUDE.md", ".mcp.json", ".gitignore",
                ".claude/settings.json", ".claude/skills/bridge-concept/SKILL.md",
                "00-index/00-start-here.md", "30-concepts/.gitkeep"]:
        assert (target / rel).exists(), rel
    assert not (target / ".pkb").exists()
    assert ".pkb/" in (target / ".gitignore").read_text(encoding="utf-8")
    assert json.loads((target / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["pkb"]["command"] == "pkb"

    if shutil.which("git"):
        log = subprocess.run(["git", "log", "--oneline"], cwd=target, capture_output=True, text=True, check=True)
        assert len(log.stdout.strip().splitlines()) == 1
        tracked = subprocess.run(["git", "ls-files"], cwd=target, capture_output=True, text=True, check=True).stdout
        assert "AGENTS.md" in tracked and ".claude/skills/bridge-concept/SKILL.md" in tracked

    # Refuses to overwrite a non-empty folder
    again = CliRunner().invoke(cli, ["init", str(target)])
    assert again.exit_code != 0 and "not empty" in again.output


def test_cli_serve_refuses_non_vault_folder(tmp_path: Path):
    """serve must not index an arbitrary folder it resolved to by mistake."""
    (tmp_path / "random.md").write_text("# not a vault\n", encoding="utf-8")
    result = CliRunner().invoke(cli, ["--vault", str(tmp_path), "serve"])
    assert result.exit_code != 0
    assert "not a pkb vault" in result.output
    assert not (tmp_path / ".pkb").exists()


def test_cli_upgrade_migrates_old_layout(tmp_path: Path):
    """upgrade refreshes agent files and flattens 30-permanent-zettelkasten/<domain>/ into 30-concepts/."""
    vault = tmp_path / "old-vault"
    (vault / "00-index").mkdir(parents=True)
    (vault / "AGENTS.md").write_text("# old contract\n", encoding="utf-8")
    (vault / "00-index" / "log.md").write_text("# my log\n- my entry\n", encoding="utf-8")
    old = vault / "30-permanent-zettelkasten"
    (old / "31-programming-ai").mkdir(parents=True)
    (old / "32-psychology-philosophy").mkdir()
    (old / "33-languages").mkdir()
    (old / "33-languages" / ".gitkeep").write_text("", encoding="utf-8")
    (old / "31-programming-ai" / "docker.md").write_text(
        "---\ntitle: Docker\n---\n# Docker\nMy own words.\n", encoding="utf-8"
    )
    (old / "32-psychology-philosophy" / "docker.md").write_text(
        "---\ntitle: Docker (metaphor)\ndomain: general\n---\nMine too.\n", encoding="utf-8"
    )

    result = CliRunner().invoke(cli, ["--vault", str(vault), "upgrade"])
    assert result.exit_code == 0, result.output

    assert not old.exists()
    moved = vault / "30-concepts" / "docker.md"
    moved2 = vault / "30-concepts" / "docker-2.md"
    assert moved.exists() and moved2.exists()
    text = moved.read_text(encoding="utf-8")
    assert "domain: programming-ai" in text and text.endswith("# Docker\nMy own words.\n")
    assert "domain: general" in moved2.read_text(encoding="utf-8")

    assert "30-concepts" in (vault / "AGENTS.md").read_text(encoding="utf-8")
    assert (vault / ".claude" / "skills" / "bridge-concept" / "SKILL.md").exists()
    assert (vault / "00-index" / "log.md").read_text(encoding="utf-8") == "# my log\n- my entry\n"

    again = CliRunner().invoke(cli, ["--vault", str(vault), "upgrade"])
    assert "already up to date" in again.output


def test_cli_upgrade_seeds_obsidian_and_gitignore(tmp_path: Path):
    """upgrade adds Obsidian's level colours once (never overwrites them) and the ignore lines."""
    vault = tmp_path / "v"
    (vault / ".obsidian").mkdir(parents=True)
    (vault / "AGENTS.md").write_text("# old\n", encoding="utf-8")
    (vault / ".gitignore").write_text(".pkb/\n", encoding="utf-8")
    CliRunner().invoke(cli, ["--vault", str(vault), "upgrade"])
    assert "level/3" in (vault / ".obsidian" / "graph.json").read_text(encoding="utf-8")
    assert ".obsidian/workspace*.json" in (vault / ".gitignore").read_text(encoding="utf-8").splitlines()

    (vault / ".obsidian" / "graph.json").write_text("{}", encoding="utf-8")
    CliRunner().invoke(cli, ["--vault", str(vault), "upgrade"])
    kept = (vault / ".obsidian" / "graph.json").read_text(encoding="utf-8")
    assert "level/3" not in kept  # colours the learner removed are not added back
    assert "kind/word" in kept  # the language colours are added once
    CliRunner().invoke(cli, ["--vault", str(vault), "upgrade"])
    assert (vault / ".obsidian" / "graph.json").read_text(encoding="utf-8") == kept
