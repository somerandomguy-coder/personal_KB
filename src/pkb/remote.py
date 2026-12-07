"""Serving the vault to any agent: bearer tokens, per-call actor, client configs.

Over Streamable HTTP every request must carry `Authorization: Bearer <token>`.
Tokens are random, shown once by `pkb token add <name>`, and stored only as
SHA-256 hashes in `.pkb/tokens.json` (ignored by the vault's git). The token's
name is the actor that the vault's history credits for that client's changes.

Over stdio there is no token: the actor is the client's own name from the MCP
handshake (e.g. `claude-code`), else PKB_ACTOR.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import hmac
import json
from pathlib import Path
import re
import secrets
from typing import Any, Optional

from fastmcp.server.auth import AccessToken, TokenVerifier
from fastmcp.server.dependencies import get_access_token
from fastmcp.server.middleware import Middleware

from pkb.history import current_actor

TOKENS_FILE = "tokens.json"
TOKEN_PREFIX = "pkb_"
NAME_RE = re.compile(r"[a-z0-9][a-z0-9._-]{0,39}")


def clean_actor(raw: Optional[str]) -> Optional[str]:
    """A name safe to put in a git trailer: lower case, no spaces or line breaks."""
    if not raw:
        return None
    name = re.sub(r"[^a-z0-9._-]+", "-", raw.strip().lower()).strip("-.")[:40]
    return name or None


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class TokenStore:
    """Named bearer tokens, kept as hashes only."""

    def __init__(self, internal_dir: Path):
        self.path = Path(internal_dir) / TOKENS_FILE

    def _load(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [t for t in data.get("tokens", []) if isinstance(t, dict)] if isinstance(data, dict) else []

    def _save(self, tokens: list[dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"tokens": tokens}, indent=2), encoding="utf-8")

    def list(self) -> list[dict[str, Any]]:
        return [{"name": t["name"], "created": t.get("created", "")} for t in self._load()]

    def add(self, name: str) -> str:
        """Create a token for `name` and return it. It cannot be shown again."""
        if not NAME_RE.fullmatch(name):
            raise ValueError("A token name is 1-40 characters: lower-case letters, digits, '.', '_' or '-'.")
        tokens = self._load()
        if any(t["name"] == name for t in tokens):
            raise ValueError(f"A token named '{name}' exists. Revoke it first to replace it.")
        token = TOKEN_PREFIX + secrets.token_urlsafe(32)
        tokens.append({"name": name, "sha256": _hash(token),
                       "created": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
        self._save(tokens)
        return token

    def revoke(self, name: str) -> bool:
        tokens = self._load()
        kept = [t for t in tokens if t["name"] != name]
        if len(kept) == len(tokens):
            return False
        self._save(kept)
        return True

    def name_for(self, token: str) -> Optional[str]:
        """The token's name, or None. Re-read on every call so revocation is immediate."""
        digest = _hash(token)
        for t in self._load():
            if hmac.compare_digest(digest, str(t.get("sha256", ""))):
                return t["name"]
        return None


class VaultTokenVerifier(TokenVerifier):
    """Accept the bearer tokens in the vault's token store; the name becomes the client id."""

    def __init__(self, store: TokenStore, base_url: Optional[str] = None):
        super().__init__(base_url=base_url)
        self.store = store

    async def verify_token(self, token: str) -> AccessToken | None:
        name = self.store.name_for(token)
        if name is None:
            return None
        return AccessToken(token=token, client_id=name, scopes=[])


def _client_name(context: Any) -> Optional[str]:
    """The client's self-reported name from the MCP handshake, if the session has one."""
    ctx = getattr(context, "fastmcp_context", None)
    if ctx is None:
        return None
    # Protocol 2026-07-28 sends clientInfo with every request, in _meta.
    try:
        meta = ctx.request_context.meta or {}
        info = meta.get("io.modelcontextprotocol/clientInfo")
        if isinstance(info, dict) and info.get("name"):
            return str(info["name"])
    except Exception:
        pass
    # Older protocol versions: from the initialize handshake.
    try:
        params = ctx.session.client_params
        info = getattr(params, "client_info", None) or getattr(params, "clientInfo", None)
        return info.name if info else None
    except Exception:
        return None


class ActorMiddleware(Middleware):
    """Credit each tool call to whoever made it.

    Order: the bearer token's name; then PKB_ACTOR if it was set (use_client_name=False);
    then the client's self-reported name; then the History's default actor.
    """

    def __init__(self, use_client_name: bool = True):
        self.use_client_name = use_client_name

    async def on_call_tool(self, context, call_next):
        actor = None
        try:
            token = get_access_token()
            actor = clean_actor(token.client_id) if token else None
        except Exception:
            actor = None
        if actor is None and self.use_client_name:
            actor = clean_actor(_client_name(context))
        reset = current_actor.set(actor)
        try:
            return await call_next(context)
        finally:
            current_actor.reset(reset)


def create_http_app(vault: Path, allowed_hosts: list[str], mock: bool = False, path: str = "/mcp"):
    """The MCP server as an ASGI app: bearer tokens on every request, strict Host checks.

    Host checks (DNS rebinding): only localhost and `allowed_hosts` are accepted, so a
    web page can't reach the server through a hostname it controls. Browser Origins are
    refused unless same-origin; coding agents don't send one.
    """
    from starlette.requests import Request
    from starlette.responses import JSONResponse

    from pkb.config import PKBConfig
    from pkb.mcp_server import create_pkb_mcp_server

    vault = Path(vault).resolve()
    store = TokenStore(PKBConfig(vault_path=vault).internal_dir)
    mcp = create_pkb_mcp_server(vault_path=vault, mock_projections=mock,
                                auth=VaultTokenVerifier(store))

    @mcp.custom_route("/health", methods=["GET"])
    async def health(request: Request) -> JSONResponse:  # for container health checks; no data
        return JSONResponse({"ok": True})

    return mcp.http_app(path=path, host_origin_protection=True,
                        allowed_hosts=[h.strip() for h in allowed_hosts if h.strip()])


# -- configs for other agents ------------------------------------------------------

AGENTS = ("claude-code", "cursor", "gemini", "codex")
# Formats: Gemini CLI checked against its docs (Dec 2026). Cursor and Codex follow their
# long-standing formats; check them against the docs for your version.
AGENT_FILES = {
    "claude-code": ".mcp.json",
    "cursor": ".cursor/mcp.json",
    "gemini": ".gemini/settings.json",
    "codex": "~/.codex/config.toml",
}
# Gemini CLI's policy parser splits server names on '_', so the name has none.
SERVER_NAME = "pkb"


def agent_config(agent: str, vault: Path, actor: Optional[str] = None,
                 url: Optional[str] = None, token_env: str = "PKB_TOKEN") -> str:
    """The MCP server entry for `agent`, as the text of its config file.

    Local (no url): the agent starts `pkb serve` itself, with the vault's absolute path.
    Remote (url): the agent connects to a running `pkb serve --transport http` with a bearer token.
    """
    if agent not in AGENTS:
        raise ValueError(f"agent must be one of {', '.join(AGENTS)}")
    actor = actor or agent
    vault_str = str(Path(vault).resolve())
    local = {"command": "pkb", "args": ["--vault", vault_str, "serve"], "env": {"PKB_ACTOR": actor}}

    if agent == "codex":
        if url:
            return (f"[mcp_servers.{SERVER_NAME}]\nurl = {json.dumps(url)}\n"
                    f"bearer_token_env_var = {json.dumps(token_env)}\n")
        args = ", ".join(json.dumps(a) for a in local["args"])
        return (f"[mcp_servers.{SERVER_NAME}]\ncommand = \"pkb\"\nargs = [{args}]\n"
                f"env = {{ PKB_ACTOR = {json.dumps(actor)} }}\n")

    if url:
        header = {"Authorization": f"Bearer ${{{token_env}}}"}
        if agent == "gemini":
            # Gemini expands variables in `env` only: the token is written in place.
            entry: dict[str, Any] = {"httpUrl": url, "headers": {"Authorization": "Bearer <paste token>"}}
        elif agent == "claude-code":
            entry = {"type": "http", "url": url, "headers": header}
        else:
            entry = {"url": url, "headers": header}
    else:
        entry = dict(local)
        if agent == "gemini":
            entry["cwd"] = vault_str
    return json.dumps({"mcpServers": {SERVER_NAME: entry}}, indent=2) + "\n"
