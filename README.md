# AI-Native Personal Knowledge Base (PKB)

An AI-native personal knowledge base with CQRS architecture, local Markdown storage, HippoRAG 2 Personalized PageRank associative graphs, and FastMCP integration.


## Learning with Claude Code

The vault is its own Claude Code project, so learning sessions get the tutoring contract while development sessions at the repo root don't.

```powershell
uv sync
cd learning-vault
claude
```

On the first run, approve the `pkb` server when Claude Code asks (or check `/mcp`). The first search downloads the embedding model once, which can take a minute or two.

What `learning-vault/` provides:

| File | Purpose |
|---|---|
| `CLAUDE.md` | Imports `AGENTS.md`, the pedagogical contract shared with other agents |
| `.mcp.json` | Starts the `pkb` MCP server (`uv run pkb serve`); the vault is found through `CLAUDE_PROJECT_DIR` |
| `.claude/skills/` | `bridge-concept`, `contrasting-cases`, `argument-map-audit`, `language-i-plus-1` |
| `.claude/settings.json` | Enforces the access policy: no edits to `10-raw-sources/`; edits to your notes and pretests ask first; read-only `pkb` tools run without prompts |

Other commands: `uv run pkb --vault learning-vault status`, `index`, `lint`, and `serve --transport sse` for the dashboard at http://127.0.0.1:8765.
