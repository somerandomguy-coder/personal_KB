# AI-Native Personal Knowledge Base (PKB)

An AI-native personal knowledge base: local Markdown notes as the source of truth, rebuildable search indexes (hybrid BM25 + vector search, with an experimental HippoRAG graph), and an MCP server that lets AI agents tutor you from your own notes.

This repository holds the code. Your knowledge lives in a separate **vault**: its own folder and its own git repository, so personal notes never end up in the code repo.

## Setup

```powershell
uv tool install --editable .
```

This puts the `pkb` command on your PATH. Editable means code changes here apply immediately. New dependencies don't: when `pyproject.toml` changes, run `uv tool install --editable . --reinstall`.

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
| `.claude/skills/` | `onboarding`, `review-session`, `bridge-concept`, `contrasting-cases`, `argument-map-audit`, `language-i-plus-1` |
| `.claude/settings.json` | Enforces the access policy: no edits to `10-raw-sources/`; edits to your notes and pretests ask first; read-only `pkb` tools run without prompts |
| `.gitignore` | Keeps `.pkb/` (the rebuildable index) and Obsidian's window state out of git |
| `.obsidian/graph.json` | Graph colour groups by `level/N` tag |

## The concept map

Each concept is one note in `30-concepts/`. The frontmatter is the map: `domain`, `area` (the bigger picture it belongs to), `requires` (prerequisites), `related`, `contrasts`, your `level` from 0 (unknown) to 5 (deep), how that level was established (`claimed`, `inferred` or `verified`), and `status` (`active` or `parked`). The body (`In my words`, `Mechanism`, `Where I've used it`, `Open questions`) is yours: agents never put their own words there.

Agents change the map only through the concept tools (`pkb_upsert_concept`, `pkb_link`, `pkb_unlink`, `pkb_set_level`). Every change needs a reason and is logged in `00-index/log.md`. Before teaching, an agent calls `pkb_get_concept` to see which prerequisites you don't know yet. See section 4 of [AGENTS.md](src/pkb/vault_template/AGENTS.md).

The vault is still plain Markdown, so Obsidian's graph view shows the same links.

### Filling notes in chat

You don't have to open Obsidian to write your notes. Say "fill in my notes" (the `fill` prompt), or "fill in Rolling update". The agent asks one question per empty section: what is it and what problem does it solve; how does it work underneath; where have you met it; what's still unclear. You answer in chat. If you're stuck it hints, but it never hands you an answer to approve. It reads your words back, typos fixed and your phrasing kept, and saves them once you agree (`pkb_write_my_words`). Each save is a commit marked `Pkb-Author: learner`.

### "What else is there?"

Learning two deployment strategies can make it look like there are only two. Ask "what else is there besides rolling updates?" (the `whats_else` prompt). The agent lists the rest of the family and adds the ones you pick (`pkb_scaffold`). They come in as level-0 stubs tagged `origin/external`, with a short summary and source under **From outside (not my words)**, so you always know what you learned and what was added for you. Your own sections stay empty for you. The concept map draws them with a dotted outline, and wrap-ups list them apart from what you learned.

### Levels

| Level | Means |
|---|---|
| 0 unknown | on the map, not met yet |
| 1 met | taught it, or written about it; not yet recalled on a later day |
| 2 remember | recalled it unaided, on a later day |
| 3 use | applied it to a typical case |
| 4 know why | trade-offs, when not to use it |
| 5 deep | how it works inside; predicts new cases |

Recall right after learning is short-term memory. So a question passed on the day you met a concept keeps it at 1, and the next day's session asks you again (`first_recall`) for level 2. If you knew something long before it entered the vault, the agent says so (`knew_before`) and the answer counts in full.

## Onboarding: "do you know X?"

Ask your agent to "map out Kubernetes" or "find out what I know about deployment" (the `onboarding` skill):

1. It lays out the area as empty concept stubs (`pkb_map_area`) with honest `requires` links, and asks what the area builds on from outside itself: its **foundations** (Kubernetes: containers, Linux networking, YAML). If none are given, it warns you, because gaps in your foundations can't be found against an empty map.
2. It asks how well you know a concept (never heard of it, heard of it, could say what it is, can use it, know why, could teach it), starting with hubs. Each answer settles others: if you can use Kubernetes, Docker is assumed known; if you've never heard of Docker, Kubernetes isn't asked. This follows Knowledge Space Theory, the theory behind ALEKS, so an area takes 10-25 questions, not one per concept.
3. Some claims get one quick check question. How often depends on how well your claims have matched your answers so far.
4. It ends with what you're ready to learn (`pkb_frontier`: concepts whose prerequisites you know, with your goals first) and any gaps (`pkb_find_gaps`). You choose; there's no fixed path. Park an area and it stops being suggested.

Foundations are checked during reviews too. When an answer shows a misconception about something underneath ("a pod is simply a docker container"), the agent records it, even if the grade was only "hard". It then checks that foundation next, and offers to map it as a prerequisite if it isn't one yet. New stubs are `unassessed` until someone asks you about them, so they never count as claims in your calibration.

To start from a [roadmap.sh](https://roadmap.sh) map instead, run `pkb import-roadmap docker` in your vault. Only topic names and how they nest are imported; the roadmap's order doesn't become prerequisites. roadmap.sh's licence allows personal use only, so the importer writes only into your vault and refuses to write into this repository.

## Seeing your tree

```powershell
pkb serve --transport sse
```

Open http://127.0.0.1:8787 for your concept map:

- Colour is your level (0 unknown to 5 deep). A faded node is rusty (low retention). A dashed outline means you're ready to learn it, and a gold outline marks a goal.
- Arrows are `requires`; dotted lines are `related`; red dashes are `contrasts`; thin lines are `area`.
- Filter by area, search, click a concept for its details and an "Open in Obsidian" link.
- The time slider at the bottom replays your vault's git history: drag it back to see how your tree grew.
- The bar on the left shows concepts per level, what's due today, what's ready to learn, and your review streak (no penalty for breaking it).

Staged flashcards moved to http://127.0.0.1:8787/flashcards.

**In Obsidian:** every concept carries a `level/N` tag, kept in step by the tools, and new vaults come with graph colour groups for those tags, so Obsidian's graph view colours notes by level too. For an existing vault, `pkb upgrade` adds the colour groups if you have none; `pkb tags` fixes the tags after hand edits.

## History

The vault is its own git repository, and every change made through a pkb tool is one commit:

```
pkb: remove edge kubernetes -requires-> docker

Reason: Kubernetes can run containerd directly; Docker is not a hard prerequisite.

Pkb-Actor: claude-code
Pkb-Op: edge.remove
Pkb-Concept: kubernetes
Pkb-Concept: docker
Pkb-Edge: kubernetes requires docker
```

Edits you make elsewhere (Obsidian, an editor) are committed separately as `outside.edit` the next time a tool runs or the server starts, so each tool commit holds only that tool's change. Ask your agent:

| Question | Tool |
|---|---|
| What happened to Docker? How did my understanding grow? | `pkb_history` (`levels_only=true`) |
| Was Kubernetes ever linked to Docker? Who removed it and why? | `pkb_edge_history` |
| Undo that | `pkb_restore`: a new commit that reverses one change; nothing is erased |
| What changed this week? | `pkb_changes` |

Plain `git log` works too: `git log --grep "Pkb-Concept: docker"`. History is recorded only when the vault is the top level of its own repository (`pkb init` sets that up); set `PKB_GIT_HISTORY=0` to turn it off.

## Your Chinese collection

Collect the Chinese you actually meet: sentences under their source (`34-sentences/`), and the words, characters and chengyu you chose to keep (`35-language/`). Looking one up shows the rest:

```text
> look up 包
包 bāo: to wrap, bag    in your collection: 包子, 面包    family: 饱, 跑
sentences: 我想买两个包子。 (Breakfast Dialogue) · 我想买面包。 (Bakery)
```

- Tell the agent "save this sentence from <source>": `pkb_capture` saves it and lists its words; you pick which to collect.
- Pinyin and glosses come from CC-CEDICT. Install it once per vault with `pkb dict download` (about 4 MB, CC BY-SA 4.0, saved in `.pkb/`).
- Links are mostly found: a word links to its characters, and an item to every sentence that contains it. Components and "I mix these up" links are added with `pkb_language_link`.
- Your own notes in each item (`## My notes`) are never written by agents.
- Obsidian's graph colours items by kind (word, character, chengyu, source).

### Reviewing Chinese

`pkb_review_session` gives a second queue for the collection, sharing the same daily budget. It asks fill-in-the-gap questions built from **your own sentences**, plus "what does this mean?" and "write the word for…". A few new items a day come in, one source at a time. Items move from new to learning to known as they stick. If you answer with another word you collected (包 for 饱), it notices, and after a couple of times suggests linking them as easily confused.

## Reviewing on your phone

`pkb serve --transport sse` also serves a review page at http://127.0.0.1:8787/review: one card at a time. You answer in your head, tap to reveal, then grade. The cards come from your own material, with no agent needed:
- "explain X": the back is your own *In my words* and *Mechanism*;
- "what does X build on?", and "X vs Y";
- questions an agent asked you before, with your answer then;
- Chinese fill-in-the-gap cards from your own sentences.

Grades schedule the next review like any other, but never change a concept's level: levels only move through questions an agent grades.

To open it on your phone, see [docs/remote.md](docs/remote.md#review-page-on-your-phone). `pkb export-cards` writes every card as JSON, for an offline app.

## Tidying the map

Ask "tidy my map" (`pkb_tidy`). It proposes, and changes nothing until you agree:
- likely duplicates, to merge (the merged note's text stays for you to fold in);
- concepts with no area whose neighbours share one;
- empty stubs untouched for two months, to park;
- prerequisites your record contradicts;
- Chinese items you keep mixing up.

Each accepted change is one commit, so you can undo it.

## Wrap-ups

"What did I learn this week?", or a report for a mentor: `pkb_wrapup`, or from a terminal:

```powershell
pkb --vault C:\Users\you\learning-vault wrapup --since 2026-12-01 --until 2026-12-07 --out week.md
```

The report covers explanations you wrote (quoted), new concepts, level changes, predictions you made before learning, reviews (and what you missed), Chinese sentences and items, and open questions. `--format json` gives the same data for scripts. For a weekly automation, schedule that command and hand the file to whatever sends your email or message.

## Other agents and remote access

Cursor, Gemini CLI, Codex and any other MCP client can use the vault. `pkb agent-config <agent>` prints the config. The server itself tells every agent the teaching rules when it connects, and offers four prompts: `learn`, `review`, `onboard` and `bridge`.

To reach the vault from other devices, run `pkb serve --transport http` with a token per agent (`pkb token add <name>`): at home over Tailscale, or on a VPS with the included Docker image and Caddy for HTTPS. See [docs/remote.md](docs/remote.md).

## Reviews

Ask your agent to "run my review". `pkb_review_session` builds a queue of about 15 minutes: concepts that are due, level claims never checked, one level-up question and one bridge between distant concepts, mixed across areas. Each question is aimed at a level and answered from memory. The agent grades it (`again`, `hard`, `good`, `easy`), and the grade applies at once: [FSRS](https://github.com/open-spaced-repetition/py-fsrs) schedules the next review and your level moves up or down. If you disagree, the agent overrides the grade and its effects are undone.

- Passing a harder question gives credit to the prerequisites it used, so you aren't asked about basics you just applied.
- A miss suggests checking the prerequisites. A confident wrong answer is flagged, because those are the errors most worth correcting.
- A verified level survives one miss; it drops a step only when the concept had gone rusty. Unverified claims drop when a probe fails.
- Past the daily budget, due items wait. Nothing piles up.

Every probe, answer and grade is kept in `50-reviews/<concept>.jsonl`, in git, because it can't be regenerated. The schedule is replayed from it.

## Commands

Run inside a vault, or pass `--vault <path>`:

| Command | Does |
|---|---|
| `pkb init <path>` | Create a new vault repository |
| `pkb upgrade [--commit]` | Refresh a vault's agent files (AGENTS.md, skills, settings) from the current template and move notes from old layouts. Your notes' text and log are not changed |
| `pkb status` | Show indexed notes and projections |
| `pkb index` | Index new and changed notes |
| `pkb import-roadmap <name or file.json> [--area] [--domain] [--commit]` | Add a roadmap.sh map to your vault as empty stubs (personal use only) |
| `pkb tags` | Fix `level/N` tags after editing levels by hand |
| `pkb dict download [--file]` | Install the CC-CEDICT Chinese dictionary into the vault's `.pkb/` |
| `pkb wrapup [--since] [--until] [--days 7] [--format markdown\|json] [--out]` | What you learned between two dates |
| `pkb export-cards [--today] [--out]` | Review cards from your vault as JSON (for a phone or offline app) |
| `pkb lookup <text>` | What your Chinese collection knows about a word, character, pinyin or English gloss |
| `pkb lint` | Check frontmatter, broken `[[wikilinks]]` and the concept map (levels, missing concepts, prerequisite cycles) |
| `pkb rebuild-projection <name\|all>` | Rebuild a search index from the notes |
| `pkb serve` | MCP server over stdio (what `.mcp.json` runs) |
| `pkb serve --transport http [--host] [--port] [--allowed-host]` | MCP over Streamable HTTP at `/mcp` (port 8788) for remote agents; every request needs a token |
| `pkb serve --transport sse` | Local dashboard at http://127.0.0.1:8787 |
| `pkb token add <name>` / `list` / `revoke <name>` | Access tokens for the HTTP server, one per agent or device |
| `pkb agent-config <claude-code\|cursor\|gemini\|codex> [--url] [--write]` | Print (or write) the MCP config that connects an agent to this vault |

## Configuration

Environment variables (or a `.env` file in the working folder):

| Variable | Default | Purpose |
|---|---|---|
| `PKB_VAULT_PATH` | `CLAUDE_PROJECT_DIR`, then the current folder | Vault location |
| `PKB_EMBEDDING_MODEL` | `BAAI/bge-small-en-v1.5` | FastEmbed model for vector search |
| `PKB_ANKICONNECT_URL` | `http://127.0.0.1:8765` | AnkiConnect, for `pkb_get_anki_words` and flashcard export |
| `PKB_ENABLE_HIPPORAG` | off | Build the experimental HippoRAG graph and enable `associative` search |
| `PKB_REVIEW_DAILY_MINUTES` | `15` | Daily review budget for `pkb_review_session` |
| `PKB_ACTOR` | `agent` | Who history credits for tool changes; the vault's `.mcp.json` sets `claude-code`. Over HTTP the token's name wins; if unset, the client's own name is used |
| `PKB_GIT_HISTORY` | on | One git commit per tool change |
| `PKB_ALLOWED_HOSTS` | (none) | Host names the HTTP server answers to besides localhost, space separated (same as `--allowed-host`) |

If you turn on HippoRAG for a vault indexed before December 2026, run `pkb rebuild-projection hipporag` once so that edited notes stop leaving old links in the graph.

## Development

```powershell
uv run --extra dev pytest
```

The roadmap is in [docs/plans/2026-12-07-learning-engine-plan.md](docs/plans/2026-12-07-learning-engine-plan.md).
