# Plan: A Language Layer, Cleanup, and Phone Review

**Date:** 2026-12-09
**Status:** L1–L4 done 2026-12-09, plus date-range wrap-ups (`pkb_wrapup`). A Flutter app is optional later: it would read `pkb export-cards`. Decisions settled: CC-CEDICT, simplified, pkb's own scheduler, order L1 → L2 → L3 → L4
**Builds on:** the learning-engine plan (phases 0–6, done) and the learner's research note on language knowledge graphs in Obsidian (2026-12-09)

---

## 1. Why language needs its own layer

The concept map fits ideas: Kubernetes *requires* containers, a concept has a *level* of understanding, and the learner explains it in their own words. A language is shaped differently:

- **Many small items.** HSK 3.0 runs from 500 words (level 1–2) to 11,000 (levels 7–9), plus about 3,000 characters to recognise. These are recognised or recalled, not "understood at level 3".
- **Items nest.** Components build characters, characters build words, words build chengyu (成语) and sentences.
- **Context is the point.** The research is consistent: words met in meaningful sentences stick better than isolated pairs. Learning same-category words side by side on day one (colours, fruit, synonyms) causes interference (Tinkham 1993/1997; Waring 1997: 25% vs 5% confusion errors; Nation 2000). Grouping *by theme* first and *by meaning* later works better.

What the learner wants is a **personal collection**: words, characters, chengyu, and sentences they collected themselves, all linked, so looking up one shows the rest. A dictionary already has the links; what's new is that every link points into the learner's own reading.

## 2. Model

### 2.1 Note types (one folder, typed by `kind`)
Following the research ("folders by note type, never by topic"), language items live in their own flat folder, `35-language/`, with `kind` in frontmatter. (Built: word, hanzi, chengyu. Components are ordinary hanzi notes linked with `semantic_comp` / `phonetic_comp`, so no separate component kind.)

| kind | Example | Holds |
|---|---|---|
| `word` | 包子 | pinyin, gloss, part of speech, HSK level, measure word |
| `hanzi` | 饱 | pinyin, gloss, semantic and phonetic components, recognise/write flags |
| `component` | 包 (comp) | role (semantic/phonetic), the family it signals |
| `chengyu` | 画蛇添足 | literal and figurative meaning, the story, if any |
| `pattern` | 把 construction | a grammar pattern (these are ideas, so they stay concepts in `30-concepts/` with `domain: languages`) |

**Sentences are not separate files.** They live where they were found: one note per source in `10-raw-sources/` (a reader chapter, a podcast, a show, a conversation), with one sentence per block (`^s12`). Capturing stays cheap and the sentence keeps its context.

### 2.2 Links, mostly found rather than typed
| Edge | How it's made |
|---|---|
| word → hanzi it contains | automatic (the characters of the word) |
| hanzi → components | from the learner or a component table |
| item → sentences it appears in | **automatic**: substring search of the collected sentences. Reliable in Chinese for words of 2+ characters, which is where the research's warning about auto-linking (identical English strings with different meanings) is weakest. Single characters are matched only inside the words that contain them |
| item → source | the source of the sentence it was captured from |
| `confusable_with` | suggested by the cleanup pass (section 3) **only once both items are known**, never on day one |
| `theme` | category notes (`Category - Food`), from the source's theme |

### 2.3 Looking something up
`pkb_lookup("包")` (and the same view in the dashboard and phone app) returns the neighbourhood in one answer:
- the character: pinyin, components, the phonetic family (饱 跑 抱 炮…);
- **your** words that contain it (包子, 面包, 钱包) and your chengyu;
- **your** sentences containing those words, each with its source;
- what you're confusing it with, and how well you know each item.

### 2.4 Who writes what
The vault's rule is "the learner owns the words, agents own the plumbing." For language:
- **Plumbing (tools may fill):** pinyin, dictionary gloss, HSK level, components, links.
- **The learner's:** which sentences to collect, mnemonics, notes on usage, their own example sentences (pushed output).

### 2.5 Reviews
- Words and chengyu are reviewed **in your own sentences**: a cloze of a sentence you collected, or listen-and-recall. Isolated word pairs only as a fallback.
- The same FSRS store (`50-reviews/`), with a new probe type per item kind, so one daily budget covers concepts and vocabulary. Anki export stays available.
- New items in a review session are drawn by theme (one source at a time), not by category.

## 3. Cleanup pass (`pkb_tidy`)
The agent proposes; the learner approves each proposal, and each one is one commit:
- likely duplicates (same thing, two notes) → keep one, alias the other;
- concepts without an area that clearly belong together → a new area;
- stubs untouched for months → park;
- for language: items you keep confusing (review history) → `confusable_with`, and a contrast note for you to write.
Never merges the learner's text: if two notes overlap, the learner rewrites the survivor.

## 4. Phone review
- `pkb export-cards` → one JSON deck built from the vault (concept explanations, prerequisites, contrasts, bridges, past probes, sentence clozes, word cards), so the app never parses Markdown.
- A review screen: one card, think or say the answer, reveal, swipe to grade. Neighbours shown as chips.
- Grades come back as review events (append-only, so git merges cleanly).
- Delivery: a mobile web page from the PC over Tailscale first (nothing to install); a Flutter app with offline sync later, if wanted (needs a private git remote).

## 5. Decisions for the learner
1. **Dictionary data:** fill pinyin and glosses automatically from CC-CEDICT (free, CC BY-SA; downloaded once into the vault's `.pkb/`, never into the code repo), or type them yourself?
2. **Script:** simplified, traditional, or both?
3. **Vocabulary reviews:** in pkb's own scheduler (one daily budget with concepts), or keep vocabulary in Anki?
4. **Order of work:** language layer, cleanup pass, or phone review first?

## 6. Phases
| Phase | Delivers |
|---|---|
| **L1. Capture and lookup** ✅ | `35-language/` kinds, source notes with sentence blocks, `pkb_capture` (paste a sentence + source → the items in it are found or created as stubs), `pkb_lookup`, Obsidian graph colours by kind |
| **L2. Language reviews** ✅ | sentence-cloze probes, recognition/recall per kind, theme-first new items |
| **L3. Cleanup** ✅ | `pkb_tidy` proposals (duplicates, areas, stale stubs, confusables) |
| **L4. Phone review** ✅ | `pkb export-cards`, mobile review page over Tailscale |
