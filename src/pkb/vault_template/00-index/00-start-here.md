---
title: Start Here - Master Vault Map & Onboarding Guide
domain: general
tags:
  - index
  - guide
  - onboarding
  - meta
aliases:
  - Start Here
  - Master Map
---

# Master Vault Map & Onboarding Guide

Welcome to your **AI-Native Personal Knowledge Base (PKB)**. This vault is engineered to facilitate deep conceptual understanding, long-term retention, and multi-domain transfer across computer science, philosophy/psychology, and language acquisition.

---

## 1. Vault Architecture Overview

Your knowledge base is organized into five functional tiers following cognitive and pedagogical constraints:

- `00-index/`: System catalogs, cross-domain maps, and append-only audit logs.
- `10-raw-sources/`: Immutable reference material (papers, book excerpts, articles, lecture notes, and media in `assets/`).
- `20-scratchpad-pretests/`: Fast unassisted hypotheses, contrasting-case pretests, and exploratory drafts.
- `30-concepts/`: **Your concept map**: one note per concept, no subfolders. Agents keep the map (links, levels) in each note's frontmatter; the body is your own explanation. The core cognitive asset of the vault.
- `40-syntheses-and-reviews/`: AI-generated vault linting reports, analogy audits, and staged flashcards awaiting review.
- `50-reviews/`: Your review history, one file per concept: every question, your answer, the grade. Written by the review tools, kept in git; it is what schedules your reviews and backs your levels.

---

## 2. Core Pedagogical Rules for Learners & Agents

1. **The Inverted LLM Wiki Rule**: An AI assistant is never permitted to write the explanation in your concept notes in `30-concepts/`; it may only create empty stubs and maintain links and levels. You must formulate notes in your own words to achieve durable learning.
2. **Phase 1 Pretesting First**: When learning something new, always attempt a contrasting-case pretest in `20-scratchpad-pretests/` before reading explanations or solutions.
3. **Wharton Progressive Hinting**: If you get stuck, request hints progressively (Level 1 Invariant $\to$ Level 2 Strategy $\to$ Level 3 Error Diagnostic) rather than asking for direct answers.
4. **Pedagogical Contracts**: Review `AGENTS.md` and `CLAUDE.md` for the complete rules governing AI interactions.

---

## 3. Active Learning Domains

### 3.1 Programming & AI (`domain: programming-ai`)
- **Focus**: Distributed systems, machine learning architectures, algorithm design, systems programming.
- **Contract**: Formulate **Knowledge-Level Invariants** ("Why is this safe/correct?") paired with **Symbol-Level Execution Traces** ("How does system state change step-by-step?").

### 3.2 Psychology & Philosophy (`domain: psychology-philosophy`)
- **Focus**: Epistemology, cognitive science, decision theory, moral philosophy, rational debate.
- **Contract**: Follow the **CAAM Golden Rule**: Every contention supported by a reason must supply at least two explicit co-premises. Audit and eliminate enthymemes (hidden assumptions).

### 3.3 Languages (`domain: languages`)
- **Focus**: Language acquisition and fluency.
- **Contract**: Balance Paul Nation's Four Strands (meaning-focused input, meaning-focused output, language-focused learning, fluency development). Consume 95%–98% comprehensible input ($i+1$) and produce pushed output (Swain).

---

## 4. Quick-Start Workflows

1. **Starting a New Concept**:
   - Ask your agent to run the `contrasting-cases` skill on the topic.
   - Commit your hypothesis to `20-scratchpad-pretests/`.
   - Discuss with the agent to bridge to existing notes via the `bridge-concept` skill.
2. **Writing a Concept Note**:
   - Ask your agent to create the concept (it makes a stub in `30-concepts/` and links it to its area and prerequisites).
   - Fill in "In my words" and "Mechanism" yourself. Short is fine; the note grows as your level rises.
   - Ask for `pkb_concept_map` to see what you know and what's next.
3. **Starting an Area** ("map out Kubernetes", "what do I know about deployment?"):
   - Ask your agent to run the `onboarding` skill. It maps the area as empty stubs, then asks "how well do you know X?" about the key concepts and infers the rest.
   - Answer honestly: some claims get one quick check question, more often if your claims tend to be optimistic.
   - At the end it offers what you're ready to learn. You pick; there's no fixed path. Park areas you've lost interest in.
   - Optional: `pkb import-roadmap docker` adds a roadmap.sh map to your vault (personal use only).
4. **Daily Review** (about 15 minutes):
   - Ask your agent to "run my review" (the `review-session` skill).
   - Answer each question from memory before looking at anything. Say how sure you are.
   - Disagree with a grade? Say so: the agent overrides it.
5. **Seeing Your Tree**:
   - Run `pkb serve --transport sse` and open http://127.0.0.1:8787: colour = level, faded = rusty, dashed outline = ready to learn. Drag the time slider to watch your tree grow.
   - Obsidian's graph view colours concepts by their `level/N` tag as well.
6. **Looking Back**:
   - Every change to your map is a git commit in this vault, with who made it and why. Ask "what happened to Docker?", "who removed that link?", "what changed this week?", or "undo that".
   - Your own edits (Obsidian, an editor) are committed too, separately, the next time a tool runs.
7. **Auditing & Flashcards**:
   - Run `pkb_lint_vault` to find missing frontmatter and broken links.
   - Run `pkb_stage_flashcards` to draft review cards for approval in the dashboard.
