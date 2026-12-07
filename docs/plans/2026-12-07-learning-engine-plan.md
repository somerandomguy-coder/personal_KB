# Development Plan: From Note Vault to Learning Engine

**Date:** 2026-12-07
**Status:** Phases 0–6 done (2026-12-07). Decisions 3 and 4 settled; 5 still open (see section 10)
**Builds on:** the review of 2026-12-07 and commit `3b7f8e1` (Claude Code wiring)

---

## 1. What we are building

A personal learning tree that any AI agent can read and update, where:

- **You own the words.** Every explanation in the tree is yours. Agents never write your understanding for you.
- **Agents own the plumbing.** Finding notes, filing, frontmatter, links, scheduling and bookkeeping are the agent's job, because that work is effort that doesn't build understanding (extraneous load).
- **Agents guide.** They find out what you know, notice gaps, quiz you, schedule reviews, and suggest connections. They don't push a fixed curriculum.
- **The tree is a repo.** Every change is versioned, attributed to who made it, and searchable, like `git log` and `git blame` for your knowledge.

The struggle stays where it builds memory and understanding: retrieving, explaining, predicting, connecting. It's removed where it only costs time: searching, organizing, remembering what to review.

---

## 2. What a piece of knowledge looks like

**One file per concept** (Docker, Kubernetes, Spacing effect, Japanese wa vs ga). It isn't a one-liner and it isn't a long essay. It grows with your level.

```markdown
---
id: docker
title: Docker
aliases: [containers]
area: deployment              # the bigger picture this belongs to
requires: [linux-processes]   # prerequisites
related: [kubernetes]         # same-level neighbours
contrasts: [virtual-machines] # easily confused with
level: 3                      # written only by pkb tools, from evidence
status: active                # active | parked
---

## In my words
<!-- yours only. 1 sentence at level 2, a few paragraphs by level 5 -->

## Mechanism
<!-- yours: one sentence with no domain words, e.g.
"bundle a process with its own view of the filesystem so it runs the same anywhere" -->

## Where I've used it
<!-- links to projects, exercises, notes -->

## Open questions

## Tutor notes
<!-- agent-only: critiques, hints, suggested links (pkb_append_critique) -->
```

**Who writes what:**

| Part | Who | Why |
|---|---|---|
| Frontmatter (links, area, level) | Agent, through pkb tools only | Plumbing. Every change is committed with a reason (section 6) |
| In my words, Mechanism, Open questions | You | Generating the explanation is the learning (generation effect, self-explanation) |
| Tutor notes | Agent | Critique and hints, never rewrites |
| Stub files (concept exists, body empty) | Agent | Marks "this exists and you're at level 0–1" without explaining it for you |

**How the note grows:** a concept starts as a stub. When you level up, the level-up prompt asks you to add to your note ("you just explained why Docker uses layers; put that in your own words"). The note is the record of what you can explain, not a copy of a source.

**The Mechanism line** is what makes cross-domain bridging work. TCP congestion control, working memory and pipeline backpressure share almost no words. They do share a mechanism: "a consumer with fixed capacity forces the producer to slow down or lose items." Writing that abstraction is what drives transfer to new problems (Gick & Holyoak 1983), and embedding it makes structural matches searchable. The 2026-12-07 review showed the current fragment graph can't do this.

---

## 3. Levels of understanding

Two separate measures per concept:

- **Depth (level 0–5):** how deeply you understand it.
- **Retention (0–100%):** how likely you are to recall it today. Memory decays, depth mostly doesn't, so they're tracked separately.

| Level | Name | You can... | How it's checked | Research mapping |
|---|---|---|---|---|
| 0 | Unknown | — | — | — |
| 1 | Heard of | recognise the name and its rough category | self-report is enough | Bloom: Remember (recognition) |
| 2 | Remember | say what it is and its key parts, without looking | free-recall question | Bloom: Remember (recall) |
| 3 | Use | apply it to a typical case | small task, scenario, or evidence from a real project | Bloom: Apply; Dreyfus: competent |
| 4 | Know why | explain the problem it solves, its trade-offs, when not to use it, what it's confused with | why/when-not questions, contrasting cases | Bloom: Analyze/Evaluate; SOLO: relational |
| 5 | Deep | explain how it works inside, predict behaviour in a new situation, connect it to other domains, teach it | novel-case prediction, mechanism explanation, bridge question | Bloom: Create; SOLO: extended abstract |

Notes on the design:

- **Your order (use before why) is kept.** Bloom's revised taxonomy puts "understand" before "apply", but its authors say the categories overlap. For practical skills, using something before knowing why matches how skill develops (Dreyfus). For concepts you can't "use" (philosophy, psychology), level 3 means applying the idea to a case or argument.
- **Levels need evidence, not just claims.** People are consistently poor judges of their own understanding (Yang et al. meta-analysis on metacomprehension accuracy). A level above 1 is set only when you pass a check for that level. Self-reports are used as starting guesses (section 4).
- **Levels can drop.** If retention falls very low and you then fail a check, the level goes down one step. Your note keeps its history.

---

## 4. Onboarding and finding gaps

### 4.1 Adaptive placement (onboarding)
Based on Knowledge Space Theory, the theory behind ALEKS (Doignon & Falmagne). ALEKS places a student with roughly 15–29 questions by choosing each question to rule out as many possible knowledge states as it can. With good question choice, the number of questions grows with the logarithm of the number of possible states, not the number of topics.

Our version:

1. You name an area or goal ("backend deployment", "Japanese grammar") or the agent proposes some from what's already in the tree.
2. The agent builds or loads the area's concept map (section 7).
3. **It asks about hub concepts first, not leaves.** For example, Kubernetes before cgroups.
   - You claim a level: "heard of / can use / know why / deep".
   - It **checks a sample** of your claims with one probe question each.
4. **It infers instead of asking everything:**
   - Pass Kubernetes at level 3 → assume level 2 or more on its prerequisites (Docker, containers), marked as *inferred*, not verified.
   - Fail Docker at level 2 → check its prerequisites.
5. **It tracks your calibration.** If your claims keep matching your probe results, it checks fewer of them. If you overclaim, it checks more. This saves you time and also trains your self-assessment.

This answers "ask me if I know this and that, and fill in the blanks": the agent fills in **the map** (which concepts exist and your level on each), never **the explanations**.

### 4.2 Gap finding during normal learning
- **Prerequisite check:** you start Kubernetes → the agent checks `requires`, sees Docker is at level 1 → one quick question about Docker before going on, or a suggestion to look at it first. It doesn't block you. You decide.
- **Sibling gaps:** you're at level 3+ on coding and testing inside the area "software delivery", but deployment is at 0 → "You know coding and testing. Do you know how deployment works?"
- **Zooming out to the bigger picture:** concepts belong to an `area`. Area notes ("Deployment", "Memory") are maps of the concepts under them. The agent checks you can explain the big picture (how the pieces fit) at level 2–4, not only the parts.

### 4.3 Flexible, not a fixed roadmap
- **The frontier** = concepts whose prerequisites you already know at level 2 or more. In Knowledge Space Theory this is the "outer fringe", the set of things you're ready to learn. Suggestions come from the frontier, ranked by your interests and goals. There's no "next lesson".
- **You can jump anywhere.** Jumping past the frontier just triggers the quick prerequisite check from 4.2.
- **Parking.** Mark an area `parked` and it stops appearing in suggestions and new-concept prompts. Reviews of parked concepts stay light (see 5.4) so nothing piles up while you're away.
- This follows self-determination theory: interest and a sense of choice keep people learning, and a forced path you've lost interest in sinks to the bottom and never gets done.

---

## 5. Review: helping you keep and deepen what you learn

### 5.1 What a review is
Not "show card, flip card". A **probe** is a question aimed at a concept *and a level*:

| Level | Example probe (Docker) |
|---|---|
| 2 | "Without looking: what is a container image, and what's in one?" |
| 3 | "Your app needs Postgres and Redis locally. What would you write and run?" |
| 4 | "Why not just use a VM? When would a VM be the better choice?" |
| 5 | "Predict what happens to disk usage when you rebuild after changing one line near the top of the Dockerfile. Why?" |
| bridge | "Docker layers and git commits are both content-addressed. Explain what that buys each of them." |

You answer **in your own words before seeing anything** (retrieval practice: Roediger & Karpicke 2006). The agent grades against a rubric, shows the gap, and asks you to correct your note if needed. Confidently wrong answers get flagged specifically, because errors you were sure about are the ones most easily corrected (hypercorrection: Butterfield & Metcalfe 2001).

### 5.2 Scheduling
- **FSRS** (the `fsrs` Python package: `Scheduler`, `Card`, `Rating`) decides when each concept is due. Grade → FSRS rating: wrong = Again, struggled = Hard, correct = Good, fast and complete = Easy. You can override the grade.
- **Implicit credit** (simplified from Math Academy's FIRe, Fractional Implicit Repetition): passing a probe on Kubernetes at level 3 gives partial review credit to Docker. Credit flows down to prerequisites, so you aren't asked about basics you just used. Failing Kubernetes raises the priority of checking its prerequisites.
- **Interleaving:** a session mixes concepts across areas instead of drilling one topic (Rohrer & Taylor 2007). This also produces bridge questions naturally.

### 5.3 Sessions
`pkb_review_session(minutes=15)` returns a short queue: due probes ranked by (1 − retention) × importance, about one level-up probe for a concept that's ready, and one bridge prompt. You can do it in any agent.

### 5.4 No guilt backlog
Normal spaced-repetition apps pile up due cards. Here there is:
- a daily cap (default 15 minutes),
- lower priority for parked areas,
- overdue items simply ranked lower, not piled up and nagging. Retention shows as "rusty" in the graph instead.

### 5.5 Where the records live
Review answers and FSRS state are **data you can't regenerate**, so they're canonical and live in the vault under git, not in `.pkb/`:
`50-reviews/<concept-id>.jsonl` with one line per event: probes (question, your answer, grade, level checked, how sure you were), implicit credit, bridges and grade overrides. FSRS state isn't stored: it's replayed from these events, so an override or a new scheduler version just works.

---

## 6. History: the learning tree as a repo

### 6.1 Design
- **The vault becomes its own git repository**, separate from the code repo. It holds personal data, and possibly imported content you can't republish (section 7), so it should be private and independent of the open-source code.
- **Every change made through a pkb tool = one commit** with structured trailers:

  ```
  pkb: remove edge kubernetes -requires-> docker

  Reason: Kubernetes can run containerd directly; Docker is not a hard prerequisite.

  Pkb-Actor: codex-cli
  Pkb-Op: edge.remove
  Pkb-Concept: kubernetes
  Pkb-Concept: docker
  ```
- **Changes made outside the tools** (Obsidian, direct file edits) are picked up on the next sync and committed with `Pkb-Actor: human` or `unknown`.

### 6.2 Agent tools
| Tool | Backed by | Answers |
|---|---|---|
| `pkb_history(concept, since?)` | `git log --grep "Pkb-Concept: <id>"` plus `git log -G` for outside edits | "What happened to Docker?" |
| `pkb_edge_history(a, b)` | the commits that touched either concept file, comparing parsed frontmatter links before and after (a plain `git log -S` would also match `[[links]]` in the body) | "Was Kubernetes ever linked to Docker? Who removed it and why?" |
| `pkb_history(concept, levels_only=true)` | level changes in the commits, plus `50-reviews/*.jsonl` | "How did my understanding of X grow?" |
| `pkb_restore(commit)` | `git revert`, keeping `log.md` append-only | Undo an agent's change |
| `pkb_changes(days)` | frontmatter diffs of recent commits | "What changed this week?" (the digest in 6.3) |

### 6.3 Making it worth looking at
Nobody reads raw logs, so the history is surfaced:
- a weekly "what changed in your tree" digest (new concepts, level-ups, removed links),
- a time slider in the graph view (section 8) showing how your tree grew.

---

## 7. Where concept maps come from

1. **The agent generates maps on demand (default).** "Map out Kubernetes" → stubs with `requires`/`area`/`related` links, committed with `Pkb-Actor`. This fits learning without a fixed roadmap: maps are created when your interest goes there.
2. **roadmap.sh import (optional, personal only).** Its licence allows personal use but forbids republishing or redistributing the content. So an importer may only write into your **private** vault, and roadmap content must never be committed to this code repo. A link back to roadmap.sh on imported stubs is fine. Done in phase 4: `pkb import-roadmap` reads the roadmap.sh API (`/api/v1-official-roadmap/<name>`; the GitHub repo no longer holds the graph), imports topic and subtopic names with their nesting as `area` links, never the order as `requires`, and refuses to write inside the code repo.
3. **Your own notes** become concepts through migration (section 9, phase 1).

---

## 8. Visualization

- **Now, zero code:** the vault is Obsidian-compatible. Once concept files carry a `level/N` tag, Obsidian's graph view can colour nodes by level using graph groups.
- **Dashboard concept map:** replace the current graph view (which shows HippoRAG phrase fragments) with the concept graph:
  - node colour = level, opacity = retention, outline = frontier ("ready to learn"),
  - edge styles for requires / related / contrasts,
  - filter by area, search, click to open the note,
  - time slider over git history,
  - a summary bar: concepts per level, due today, current streak (no penalty for breaking it).

---

## 9. Agent access: local and remote

### 9.1 Works with any agent: what that requires
Today, any MCP-capable local agent (Claude Code, Codex CLI, Gemini CLI, Cursor, and others) *can* start `pkb serve` over stdio, but:
- the teaching rules live in `AGENTS.md` and Claude-only skills, so an agent that connects only through MCP (especially remote or web agents) never sees them;
- nothing records *which* agent made a change.

Fixes:
- put the contract into the server itself: the MCP `instructions` field, plus MCP prompts (`learn`, `review`, `onboard`, `bridge`) that every MCP client can list;
- tools enforce the rules by design. `pkb_get_probe` doesn't return the answer key; `pkb_grade_answer` needs your answer first. An agent could still leak an answer, but the default path doesn't;
- every write tool records `actor` (from the client name or token identity) into the commit trailer;
- ship config snippets for Codex, Gemini CLI and Cursor next to the Claude Code `.mcp.json`.

### 9.2 Hosting on a VPS
Built in phase 6 (guide: `docs/remote.md`); OAuth for web connectors is not. What it needed:
1. **Real HTTP transport.** `pkb serve --transport sse` currently starts the dashboard, not an MCP endpoint. Add FastMCP's streamable HTTP transport.
2. **Auth.** A bearer token per agent works for CLI agents. The claude.ai and ChatGPT web connectors expect OAuth (verify before building). Validate Host/Origin headers: FastMCP's HTTP transport without that was open to DNS rebinding (CVE-2025-66416).
3. **Vault sync.** The vault repo lives on the server. Your laptop syncs with git (Obsidian Git plugin or `git pull`). Agents write only frontmatter and tutor notes, which keeps merge conflicts with your writing rare.
4. **One writer at a time.** A lock in the server process serializes commits.
5. **Deployment.** Dockerfile + Caddy for HTTPS, a guide, and a backup = the git remote.
6. **Cheaper alternative:** keep the server at home and reach it over Tailscale.

---

## 10. Phases

Each phase ends with something you can use. Earlier phases don't depend on later ones.

| Phase | Delivers | Key work |
|---|---|---|
| **0. Fix the base** ✅ | Correct behaviour | Bugs from the review: stale graph links after edits, pretest overwrite, due-vs-known words, system files indexed as notes. Move the vault to its own git repo, with a template in the code repo. Turn off HippoRAG by default; hybrid search is the default |
| **1. Concept model** ✅ | Concepts, levels, links | Concept schema (section 2), `requires`/`area`/`related`/`contrasts`, the level field, Mechanism line, lint rules, migration of existing notes (`pkb upgrade`), tools `pkb_get_concept`/`pkb_upsert_concept`/`pkb_set_level`/`pkb_concept_map` (frontmatter only), `pkb_link`/`pkb_unlink` with a required reason |
| **2. History** ✅ | git log / blame for knowledge | Commit-per-tool-call with trailers, outside-edit auto-commit, `pkb_history`, `pkb_edge_history`, `pkb_restore` |
| **3. Review loop** ✅ | Quizzes and scheduling | Probes per level, rubric grading, FSRS scheduling, `50-reviews/*.jsonl`, implicit credit, interleaved `pkb_review_session`, level-up/down rules, bridge prompts using Mechanism-line embeddings |
| **4. Onboarding & gaps** ✅ | "Do you know X?" | Adaptive placement, calibration tracking, frontier, prerequisite and sibling gap checks, parking, on-demand map generation, optional roadmap.sh importer (private vault only) |
| **5. Visualization** ✅ | See your tree | Concept-map dashboard, time slider, Obsidian `level/N` tags |
| **6. Any agent, anywhere** ✅ | Remote and multi-agent | Server instructions + MCP prompts, actor tracking, streamable HTTP + auth, Docker/Caddy guide, configs for other agents |

Suggested order: 0 → 1 → 3 → 2 → 4 → 5 → 6. The review loop comes before history because it's the highest-value learning feature. History is cheap once phase 1 routes all writes through tools.

### Open decisions
1. ~~**Folder layout**~~ Done in phase 1: one flat `30-concepts/` folder; `domain` and `area` live in frontmatter. `pkb upgrade` moves notes from the old layout.
2. ~~**Separate vault repo**~~ Done in phase 0: `pkb init` creates a vault repo from `src/pkb/vault_template/`.
3. ~~**Grading**~~ Decided: the agent's grade applies immediately; `pkb_override_review` changes it.
4. ~~**Daily review cap**~~ Decided: 15 minutes (`PKB_REVIEW_DAILY_MINUTES`); a session can go past it when you ask.
5. **Remote first or local first:** is the VPS needed soon, or is local plus Tailscale enough for now? Both are now supported (`docs/remote.md`); which one to run, and where the vault's private git remote lives, is yours to choose.

---

## 11. Sources

**Learning science**
- Dunlosky et al. (2013), *Improving Students' Learning With Effective Learning Techniques*: practice testing and distributed practice rated high utility.
- Roediger & Karpicke (2006): the testing effect.
- Bjork (1994): desirable difficulties.
- Sweller: cognitive load theory (extraneous load); Kalyuga et al. (2003): expertise reversal.
- Anderson & Krathwohl (2001): revised Bloom's taxonomy. Biggs & Collis (1982): SOLO taxonomy. Dreyfus & Dreyfus: skill acquisition model.
- Chi et al. (1994): self-explanation. Gick & Holyoak (1983): schema induction and analogical transfer. Gentner (1983): structure-mapping.
- Butterfield & Metcalfe (2001): hypercorrection effect.
- Rohrer & Taylor (2007): interleaved practice.
- Deci & Ryan: self-determination theory.
- Yang, Zhao, Yuan, Luo & Shanks: meta-analysis of metacomprehension accuracy — https://discovery.ucl.ac.uk/10150804/2/Shanks_Mind%20the%20Gap%20Between%20Comprehension%20and%20Metacomprehension_AAM.pdf

**Adaptive placement and scheduling**
- Knowledge Space Theory — https://en.wikipedia.org/wiki/Knowledge_space ; Falmagne et al., *Knowledge Spaces and Learning Spaces* — https://arxiv.org/pdf/1511.06757
- ALEKS assessment (15–29 questions) — https://www.mheducation.com/content/dam/mhe/research/prek-12/essa-tier-4/aleks-practical-perspective-knowledge-space-theory.pdf
- Skycak, *Individualized spaced repetition in hierarchical knowledge structures* (FIRe) — https://www.justinmath.com/individualized-spaced-repetition-in-hierarchical-knowledge-structures ; Math Academy, How It Works — https://mathacademy.com/how-our-ai-works
- py-fsrs — https://open-spaced-repetition.github.io/py-fsrs/fsrs.html ; https://pypi.org/project/fsrs

**Infrastructure**
- FastMCP HTTP deployment — https://gofastmcp.com/deployment/http ; bearer auth — https://gofastmcp.com/clients/auth/bearer
- MCP Python SDK authorization — https://py.sdk.modelcontextprotocol.io/run/authorization/
- roadmap.sh content licence (personal use only, no republishing) — https://raw.githubusercontent.com/nilbuild/developer-roadmap/master/license
