"""Tests for serving the vault to any agent: tokens, HTTP transport, actor, prompts, configs."""

from __future__ import annotations

import json
from pathlib import Path
import socket
import subprocess
import threading
import time
import tomllib

import httpx
import mcp.types as mt
import pytest
from click.testing import CliRunner
from fastmcp import Client
from fastmcp.client.auth import BearerAuth

from pkb.cli import cli
from pkb.concepts import CONCEPTS_DIR
from pkb.mcp_server import create_pkb_mcp_server
from pkb.remote import TokenStore, agent_config, clean_actor, create_http_app


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=repo,
                          capture_output=True, text=True, encoding="utf-8", check=True).stdout


@pytest.fixture
def vault(tmp_path: Path, monkeypatch) -> Path:
    v = tmp_path / "vault"
    (v / CONCEPTS_DIR).mkdir(parents=True)
    (v / "00-index").mkdir()
    (v / "AGENTS.md").write_text("# contract\n", encoding="utf-8")
    (v / ".gitignore").write_text(".pkb/\n", encoding="utf-8")
    git(v, "init", "-q")
    git(v, "add", "-A")
    git(v, "commit", "-q", "-m", "init")
    monkeypatch.delenv("PKB_ACTOR", raising=False)
    monkeypatch.setenv("PKB_MOCK_PROJECTIONS", "1")
    return v


def last_actor(vault: Path) -> str:
    return git(vault, "log", "-1", "--format=%(trailers:key=Pkb-Actor,valueonly,separator=)").strip()


# -- tokens ---------------------------------------------------------------------------

def test_tokens_are_stored_as_hashes_and_revocable(tmp_path: Path):
    store = TokenStore(tmp_path)
    token = store.add("cursor-laptop")
    assert token.startswith("pkb_") and len(token) > 40
    assert token not in (tmp_path / "tokens.json").read_text(encoding="utf-8")
    assert store.name_for(token) == "cursor-laptop"
    assert store.name_for(token + "x") is None
    assert [t["name"] for t in store.list()] == ["cursor-laptop"]
    with pytest.raises(ValueError):
        store.add("cursor-laptop")
    with pytest.raises(ValueError):
        store.add("Bad Name\n")
    assert store.revoke("cursor-laptop") and store.name_for(token) is None
    assert not store.revoke("cursor-laptop")


def test_actor_names_are_safe_for_git_trailers():
    assert clean_actor("Cursor Agent") == "cursor-agent"
    assert clean_actor("evil\nPkb-Op: restore") == "evil-pkb-op-restore"
    assert clean_actor("   ") is None and clean_actor(None) is None


# -- actor, prompts, instructions -----------------------------------------------------

@pytest.mark.asyncio
async def test_client_name_is_the_actor_unless_pkb_actor_is_set(vault: Path, monkeypatch):
    server = create_pkb_mcp_server(vault_path=vault, mock_projections=True)
    async with Client(server, client_info=mt.Implementation(name="Gemini CLI", version="1")) as c:
        await c.call_tool("pkb_upsert_concept", {"title": "Docker", "domain": "programming-ai", "reason": "t"})
    assert last_actor(vault) == "gemini-cli"

    monkeypatch.setenv("PKB_ACTOR", "my-laptop")
    server = create_pkb_mcp_server(vault_path=vault, mock_projections=True)
    async with Client(server, client_info=mt.Implementation(name="Gemini CLI", version="1")) as c:
        await c.call_tool("pkb_upsert_concept", {"title": "Podman", "domain": "programming-ai", "reason": "t"})
    assert last_actor(vault) == "my-laptop"


@pytest.mark.asyncio
async def test_prompts_and_instructions_are_served(vault: Path):
    server = create_pkb_mcp_server(vault_path=vault, mock_projections=True)
    assert "Never write your own explanation into a concept note" in server.instructions
    async with Client(server) as c:
        assert {p.name for p in await c.list_prompts()} == {"learn", "review", "onboard", "bridge", "fill", "whats_else"}
        tools = {t.name for t in await c.list_tools()}
        assert "pkb_review_session" in tools and "learn" not in tools
        text = (await c.get_prompt("learn", {"concept": "Raft"})).messages[0].content.text
        assert "pkb_get_concept('Raft')" in text and "contrasting cases" in text


# -- HTTP -----------------------------------------------------------------------------

def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def http_server(vault: Path):
    import uvicorn

    token = TokenStore(vault / ".pkb").add("phone")
    port = _free_port()
    app = create_http_app(vault, ["kb.example.com"], mock=True)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}", token
    server.should_exit = True
    thread.join(timeout=5)


@pytest.mark.asyncio
async def test_http_requires_a_token_and_a_known_host(http_server, vault: Path):
    base, token = http_server
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    assert httpx.get(f"{base}/health").json() == {"ok": True}
    assert httpx.post(f"{base}/mcp", json=body).status_code == 401
    assert httpx.post(f"{base}/mcp", json=body, headers={"Authorization": "Bearer pkb_nope"}).status_code == 401
    rebinding = {"Authorization": f"Bearer {token}", "Host": "attacker.example"}
    assert httpx.post(f"{base}/mcp", json=body, headers=rebinding).status_code == 421

    async with Client(f"{base}/mcp", auth=BearerAuth(token)) as c:
        await c.call_tool("pkb_upsert_concept", {"title": "Raft", "domain": "programming-ai", "reason": "remote"})
    assert last_actor(vault) == "phone"

    TokenStore(vault / ".pkb").revoke("phone")
    assert httpx.post(f"{base}/mcp", json=body, headers={"Authorization": f"Bearer {token}"}).status_code == 401


# -- CLI and agent configs ------------------------------------------------------------

def test_serve_http_refuses_without_tokens_and_token_cli(vault: Path):
    runner = CliRunner()
    result = runner.invoke(cli, ["--vault", str(vault), "serve", "--transport", "http"])
    assert result.exit_code != 0 and "pkb token add" in result.output

    result = runner.invoke(cli, ["--vault", str(vault), "token", "add", "codex"])
    assert result.exit_code == 0
    token = next(w for w in result.output.split() if w.startswith("pkb_"))
    assert TokenStore(vault / ".pkb").name_for(token) == "codex"
    assert "codex" in runner.invoke(cli, ["--vault", str(vault), "token", "list"]).output
    assert runner.invoke(cli, ["--vault", str(vault), "token", "revoke", "codex"]).exit_code == 0
    assert not git(vault, "status", "--porcelain").strip()  # tokens never reach the history


def test_agent_configs_parse(vault: Path):
    for agent in ("claude-code", "cursor", "gemini"):
        entry = json.loads(agent_config(agent, vault))["mcpServers"]["pkb"]
        assert entry["command"] == "pkb" and entry["args"][:2] == ["--vault", str(vault.resolve())]
        assert entry["env"]["PKB_ACTOR"] == agent
    assert json.loads(agent_config("gemini", vault, url="https://kb.example.com/mcp"))["mcpServers"]["pkb"]["httpUrl"]
    assert json.loads(agent_config("cursor", vault, url="https://x/mcp"))["mcpServers"]["pkb"]["url"] == "https://x/mcp"

    codex = tomllib.loads(agent_config("codex", vault))["mcp_servers"]["pkb"]
    assert codex["args"][1] == str(vault.resolve()) and codex["env"]["PKB_ACTOR"] == "codex"
    remote = tomllib.loads(agent_config("codex", vault, url="https://x/mcp"))["mcp_servers"]["pkb"]
    assert remote == {"url": "https://x/mcp", "bearer_token_env_var": "PKB_TOKEN"}


def test_agent_config_write_never_overwrites(vault: Path, tmp_path: Path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.chdir(project)
    runner = CliRunner()
    args = ["--vault", str(vault), "agent-config", "cursor", "--write"]
    assert runner.invoke(cli, args).exit_code == 0
    assert json.loads((project / ".cursor" / "mcp.json").read_text(encoding="utf-8"))["mcpServers"]["pkb"]
    result = runner.invoke(cli, args)
    assert result.exit_code != 0 and "exists" in result.output
