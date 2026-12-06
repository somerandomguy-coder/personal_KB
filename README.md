# AI-Native Personal Knowledge Base (PKB)

An AI-native personal knowledge base: local Markdown notes as the source of truth, rebuildable search indexes (hybrid BM25 + vector search, with an experimental HippoRAG graph), and an MCP server that lets AI agents tutor you from your own notes.

This repository holds the code. Your knowledge lives in a separate **vault**: its own folder and its own git repository, so personal notes never end up in the code repo.

## Setup

```powershell
uv tool install --editable .
```

This puts the `pkb` command on your PATH. Editable means code changes here apply immediately.

```powershell
pkb init C:\path\to\learning-vault
```

This creates a vault from [src/pkb/vault_template](src/pkb/vault_template) and makes it a git repository with a first commit. Keep that repository private: it holds your notes and learning history.

## Learning with Claude Code

```powershell
cd C:\path\to\learning-vault
claude
```

On the first run, approve the `pkb` server when Claude Code asks (or check `/mcp`). The first search downloads the embedding model once, which can take a minute or two.

What the vault provides:

| File | Purpose |
|---|---|
| `AGENTS.md` | The pedagogical contract, readable by any agent |
| `CLAUDE.md` | Imports `AGENTS.md` for Claude Code |
| `.mcp.json` | Starts `pkb serve`; the server finds the vault through `CLAUDE_PROJECT_DIR` |
| `.claude/skills/` | `bridge-concept`, `contrasting-cases`, `argument-map-audit`, `language-i-plus-1` |
| `.claude/settings.json` | Enforces the access policy: no edits to `10-raw-sources/`; edits to your notes and pretests ask first; read-only `pkb` tools run without prompts |
| `.gitignore` | Keeps `.pkb/` (the rebuildable index) out of git |

## Commands

Run inside a vault, or pass `--vault <path>`:

| Command | Does |
|---|---|
| `pkb init <path>` | Create a new vault repository |
| `pkb status` | Show indexed notes and projections |
| `pkb index` | Index new and changed notes |
| `pkb lint` | Check frontmatter and broken `[[wikilinks]]` |
| `pkb rebuild-projection <name\|all>` | Rebuild a search index from the notes |
| `pkb serve` | MCP server over stdio (what `.mcp.json` runs) |
| `pkb serve --transport sse` | Local dashboard at http://127.0.0.1:8787 |

## Configuration

Environment variables (or a `.env` file in the working folder):

| Variable | Default | Purpose |
|---|---|---|
| `PKB_VAULT_PATH` | `CLAUDE_PROJECT_DIR`, then the current folder | Vault location |
| `PKB_EMBEDDING_MODEL` | `BAAI/bge-small-en-v1.5` | FastEmbed model for vector search |
| `PKB_ANKICONNECT_URL` | `http://127.0.0.1:8765` | AnkiConnect, for `pkb_get_anki_words` and flashcard export |
| `PKB_ENABLE_HIPPORAG` | off | Build the experimental HippoRAG graph and enable `associative` search |

If you turn on HippoRAG for a vault indexed before December 2026, run `pkb rebuild-projection hipporag` once so that edited notes stop leaving old links in the graph.

## Development

```powershell
uv run --extra dev pytest
```

The roadmap is in [docs/plans/2026-12-07-learning-engine-plan.md](docs/plans/2026-12-07-learning-engine-plan.md).
