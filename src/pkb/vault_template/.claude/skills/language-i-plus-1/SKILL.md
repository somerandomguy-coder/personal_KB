---
name: language-i-plus-1
description: Generate 95%-98% comprehensible input passages calibrated to learner lexicon and drive Swain pushed output across Paul Nation's Four Strands.
---

# Language-i-Plus-1 Skill: Calibrated Comprehensible Input & Pushed Output

## Overview
This skill operationalizes language acquisition pedagogy in `30-permanent-zettelkasten/33-languages/`. 

It synthesizes **Paul Nation's Four Strands**, **Stephen Krashen's $i+1$ Comprehensible Input Hypothesis**, and **Merrill Swain's Pushed Output Hypothesis**. The agent generates reading and listening texts calibrated so that **95%–98% of tokens** match the learner's known lexicon (queried from Anki FSRS), embedding target grammar and vocabulary ($i+1$) in natural, inferable contexts, followed immediately by communicative production challenges.

---

## Pedagogical Principles

1. **Paul Nation's Four Strands**:
   Language learning activities must maintain an equal balance:
   - **Meaning-Focused Input (25%)**: Reading/listening to authentic, interesting messages where 95%–98% of words are known.
   - **Meaning-Focused Output (25%)**: Writing/speaking to convey real meaning under communicative tension (Swain's Pushed Output).
   - **Language-Focused Learning (25%)**: Explicit study of grammar rules, collocations, and pronunciation.
   - **Fluency Development (25%)**: Rapid processing and production of already-known language under time constraints.
2. **The 95%–98% Comprehensible Input ($i+1$) Rule**:
   - If a passage has $<95\%$ known words, the learner suffers cognitive overload, resorts to constant dictionary lookups, and loses communicative flow.
   - If a passage has $100\%$ known words, no new acquisition occurs (fluency only).
   - At $95\%–98\%$ known words, the learner can naturally deduce the meaning of the remaining $2\%–5\%$ unknown words ($i+1$) from contextual cues.
3. **Merrill Swain's Pushed Output Hypothesis**:
   - Receptive comprehension (reading/listening) can succeed with semantic guessing.
   - Only productive output (speaking/writing) forces the learner to process language syntactically, noticing the gap between their interlanguage and native norms.

---

## Tool Execution Flow

1. **Inspect Known Lexicon**:
   Invoke `pkb_get_anki_words(deck_name="<language-deck>", status="known", limit=200)` for the learner's mature vocabulary (the 95%–98% base), and `status="due"` for the few target words to recycle in context.
2. **Select Target $i+1$ Primitives**:
   Select 2–3 new vocabulary items or 1 target grammatical pattern (e.g. subjunctive clause, passive causative).
3. **Generate Calibrated Passage**:
   Draft a natural, context-rich story, dialogue, or news blurb in the target language where 95%–98% of tokens are drawn from the known lexicon, with the target $i+1$ items naturally integrated.
4. **Comprehension Verification**:
   Ask 1–2 meaning-focused questions in the target language (no English translation).
5. **Swain Pushed Output Prompt**:
   Challenge the learner to construct an original response, continuation, or argument utilizing the target structures.
6. **Stage Flashcards**:
   When new vocabulary is solidified, offer to stage atomic cards into `40-syntheses-and-reviews/` via `pkb_stage_flashcards(source_note="...", cards=[...])`.

---

## Output Template

```markdown
### Strand 1: Calibrated Comprehensible Input ($i+1$)

**Lexical Level**: 95%–98% Known Vocabulary (Anchored on FSRS mature words)  
**Target $i+1$ Items**: *[Item 1]*, *[Item 2]*

#### [Passage Title in Target Language]
> [Target language text of 120–200 words, highly contextualized and engaging]

---

### Meaning-Focused Comprehension Check
1. [Target language question verifying understanding of main idea]
2. [Target language question requiring context-based inference of the $i+1$ word]

---

### Strand 2: Swain Pushed Output Challenge
Now produce your own response:
- **Scenario**: [Realistic communicative context]
- **Constraint**: Compose 3–5 sentences expressing [specific meaning] using *[Target $i+1$ Item]* without looking up vocabulary.
- **Goal**: Notice how your grammar organizes the sentence under communicative intent.
```

---

## Rules & Inverted LLM Wiki Constraint
- Do not provide direct dictionary definitions or translations before the learner attempts comprehension and output.
- Never write the learner's journal entries in `30-permanent-zettelkasten/33-languages/`; only provide critique and feedback.
