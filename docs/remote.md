# Using the vault from any agent, anywhere

There are three ways to connect an agent, from simplest to most reachable:

| | Agent runs on | Server | Auth |
|---|---|---|---|
| **Local** | the machine with the vault | the agent starts `pkb serve` itself (stdio) | none needed |
| **Home + Tailscale** | any of your devices | `pkb serve --transport http` on your own machine | bearer token, private network |
| **VPS** | anywhere | the Docker image behind Caddy (HTTPS) | bearer token |

Every agent gets the same teaching rules: the server sends a summary of `AGENTS.md` when an agent connects, and offers four prompts any MCP client can list (`learn`, `review`, `onboard`, `bridge`). Every change an agent makes is one commit in the vault's history, credited to it (`Pkb-Actor`).

## Who gets credited

For each tool call, in this order:
1. over HTTP, the **token's name** (`pkb token add cursor-laptop` → `cursor-laptop`);
2. `PKB_ACTOR`, if set (the configs below set it to the agent's name);
3. the name the client reports when it connects (e.g. `gemini-cli`);
4. `agent`.

## Local: any agent on this machine

Print the config for your agent; it uses the vault's absolute path, so it works from any project folder:

```powershell
pkb --vault C:\path\to\learning-vault agent-config cursor
```

| Agent | Where the config goes | |
|---|---|---|
| `claude-code` | `.mcp.json` in the vault (already there after `pkb init`) | |
| `cursor` | `.cursor/mcp.json` in a project, or `~/.cursor/mcp.json` | |
| `gemini` | `.gemini/settings.json` in a project, or `~/.gemini/settings.json` | format checked against the Gemini CLI docs |
| `codex` | `~/.codex/config.toml` | |

Add `--write` to create the project file in the current folder (Cursor, Gemini, Claude Code). It never overwrites an existing file; merge the printed entry by hand instead. The Cursor and Codex formats follow their long-standing documentation; if your version differs, check its MCP docs.

## Home + Tailscale (no public server)

Keep the vault where it is and reach it from your other devices over your Tailscale network.

```powershell
pkb --vault C:\path\to\learning-vault token add phone
pkb --vault C:\path\to\learning-vault serve --transport http --host 0.0.0.0 --allowed-host my-pc.tailnet-name.ts.net
```

- Agents connect to `http://my-pc.tailnet-name.ts.net:8788/mcp` with the header `Authorization: Bearer <token>`.
- `--allowed-host` must be the name clients use. Any other `Host` is refused (this blocks DNS-rebinding attacks from web pages).
- For HTTPS inside the tailnet, `tailscale serve --bg 8788` gives you `https://my-pc.tailnet-name.ts.net/mcp`; bind pkb to `127.0.0.1` then.
- Allow port 8788 in the Windows firewall only for the Tailscale interface.

## From your phone

Two routes, depending on which app you learn in:

- **Drive the agent on your PC from the phone** (works now, nothing to build). Claude Code keeps running on the PC with the local stdio server; the phone is only the screen. Use Claude Code's Remote Control, or an SSH app over Tailscale. No tokens, no open port.
- **The Claude mobile app with the vault as a connector** (not built). Connectors are called from Anthropic's servers, not from the phone, so a Tailscale-only address can't be reached. It would need a public HTTPS address (for example Tailscale Funnel) and OAuth, which pkb doesn't have yet.

An MCP client that runs *on* the phone and supports bearer tokens can use the Tailscale setup above directly.

## Review page on your phone

The review page (`/review`) needs no agent, so it works without the Claude app. Keep the dashboard on your PC bound to localhost and let Tailscale publish it only inside your tailnet:

```powershell
pkb --vault C:\Users\you\learning-vault serve --transport sse
```

```powershell
tailscale serve --bg 8787
```

Then open `https://<your-pc>.<tailnet>.ts.net/review` on the phone, and add it to the home screen for an app-like icon. Only devices signed in to your tailnet can reach it. The dashboard has no login of its own, so never publish it with `tailscale funnel` or a public proxy. Grades sent from any other site's page are refused.

## VPS with Docker and Caddy

On the server (Docker and a DNS name pointing at it):

```bash
git clone <your private vault remote> /srv/learning-vault
sudo chown -R 1000 /srv/learning-vault          # the container runs as uid 1000
git clone https://github.com/somerandomguy-coder/personal_KB.git /opt/pkb && cd /opt/pkb/deploy
export PKB_DOMAIN=kb.example.com PKB_VAULT=/srv/learning-vault
docker compose run --rm pkb pkb --vault /vault token add laptop   # shows the token once
docker compose up -d
curl https://kb.example.com/health                                 # {"ok":true}
```

Caddy gets the HTTPS certificate and publishes only `/mcp` and `/health`; the dashboard is not exposed.

Connect an agent:

```powershell
pkb agent-config cursor --url https://kb.example.com/mcp
```

The printed config reads the token from `PKB_TOKEN` (Gemini doesn't expand variables in headers: paste the token in place there).

### Keeping the vault in sync

The vault on the server is a git repository. Agents commit there; you write on your laptop. Sync both through a **private** git remote:

- on the server, a cron job: `cd /srv/learning-vault && git pull --rebase && git push` every few minutes;
- on your laptop, the Obsidian Git plugin or `git pull --rebase` / `git push`.

Agents only change frontmatter and append tutor notes, while you write the bodies, so conflicts are rare. The remote is also your backup.

### Tokens

| | |
|---|---|
| `pkb token add <name>` | one per agent or device; shown once, stored as a SHA-256 hash in `.pkb/tokens.json` (never committed) |
| `pkb token list` | names and dates |
| `pkb token revoke <name>` | takes effect at once, even while the server runs |

`pkb serve --transport http` refuses to start until at least one token exists.

## What this does not cover yet

- **Web connectors** (claude.ai, ChatGPT) expect OAuth, not a bearer token. Bearer tokens cover CLI and IDE agents.
- **One server process per vault.** Tool calls run one at a time in that process, so commits never interleave. Don't run two servers on the same vault folder.
