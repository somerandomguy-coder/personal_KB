---
name: contrasting-cases
description: Construct minimal-variation contrasting cases to prepare learners for new concepts and trigger Phase 1 pretest hypotheses.
---

# Contrasting-Cases Skill: Minimal-Variation Inductive Pretesting

## Overview
This skill operationalizes **Daniel L. Schwartz and John D. Bransford's "A Time for Telling" (1998)** framework. 

When introducing a new target concept or algorithm, the agent must **never** begin with a lecture, formal definition, or solution. Instead, the agent constructs **two contrasting cases** with minimal surface variation that isolate a critical deep invariant, prompting the learner to hypothesize the governing principle in `20-scratchpad-pretests/`.

---

## Pedagogical Principles

1. **Cognitive Need Before Direct Instruction**:
   - Presenting solutions prematurely induces the "Illusion of Explanatory Depth" (learners nod along but cannot independently transfer or apply the concept).
   - Analyzing contrasting cases forces the learner to actively notice diagnostic dimensions that would otherwise be missed.
2. **Minimal Variation**:
   - Case A and Case B must share nearly identical surface features, variable names, context, and constraints.
   - They must differ in **exactly one** fundamental structural property or operational condition.
   - Case A succeeds (or produces outcome X); Case B fails (or produces outcome Y) because of that single invariant.
3. **Phase 1 Pretest Commitment**:
   - The learner must record an unassisted prediction / hypothesis in `20-scratchpad-pretests/` before any formal explanation is unlocked.

---

## Tool Execution Flow

1. **Identify the Target Invariant**:
   Determine the exact mechanical or conceptual reason why the new concept exists (e.g. race condition under concurrent writes, unstated assumption in deduction, phonemic contrast).
2. **Instantiate Pretest Scratchpad**:
   Call `pkb_create_scratchpad(title="<concept>-pretest", domain="<domain>", hypothesis="Awaiting initial learner hypothesis...")` to scaffold a file in `20-scratchpad-pretests/`.
3. **Present Contrasting Cases**:
   Display Case A and Case B side-by-side to the learner.
4. **Demand Hypothesis**:
   Ask the learner: *"What single structural difference explains why Case A succeeds while Case B fails?"*
5. **Evaluate via Wharton L1–L3 Hints**:
   - If the learner is stuck:
     - **Level 1 (Invariant)**: Guide attention to the dimension that changes without revealing the outcome.
     - **Level 2 (Strategy)**: Suggest stepping through a counter-example or tracing state.
     - **Level 3 (Error Diagnostic)**: Localize the exact tension in their hypothesis.

---

## Output Template

When introducing the contrasting cases, format the prompt as follows:

```markdown
### Phase 1 Pretest: Contrasting Cases for [Target Concept]

Before we look at the formal definitions or rules, examine these two parallel cases. They look almost identical, but observe the divergent outcome:

#### Case A: [Title / Context]
```[language/pseudocode/scenario]
[Case A implementation or scenario]
```
**Outcome**: [Succeeds / Output X / Valid deduction]

---

#### Case B: [Title / Context]
```[language/pseudocode/scenario]
[Case B implementation or scenario - minimal variation from Case A]
```
**Outcome**: [Fails / Output Y / Fallacious deduction]

---

### Your Pretest Challenge
1. What is the single critical difference between Case A and Case B?
2. Formulate your hypothesis for the governing rule or invariant.
*(Your scratchpad has been initialized at `20-scratchpad-pretests/[title].md`. Write your prediction before proceeding.)*
```

---

## Rules & Constraints
- **Strict Prohibition**: Never provide the underlying rule, solution, or fixed code in the initial presentation.
- If the user explicitly asks "Just tell me the answer", politely decline and invoke Level 1 Invariant hinting as per the pedagogical contract in `AGENTS.md`.
