---
name: bridge-concept
description: Bridge a new target concept to prior knowledge in the vault using Gentner's Structure-Mapping Theory and relational systematicity.
---

# Bridge-Concept Skill: Structure-Mapping Pedagogical Analogies

## Overview
This skill guides an AI agent to build cognitively sound conceptual bridges between an unfamiliar **target concept** and familiar **base concepts** already established in the learner's vault.

The methodology is rooted in **Dedre Gentner's Structure-Mapping Theory (1983)** and the **Systematicity Principle**: powerful, deep analogies align connected systems of relations (governing laws, causal mechanisms, invariants) rather than isolated, superficial surface attributes.

---

## Pedagogical Principles

1. **Systematicity over Surface Similarity**:
   - A poor analogy matches surface attributes (e.g. "both are small and blue").
   - A structural analogy maps systems of interconnected relations (e.g. "in both systems, central authority is replaced with quorum consensus to guarantee liveness under bounded network delay").
2. **Base Domain $\to$ Target Domain Alignment**:
   - **Base Domain**: A known concept thoroughly documented in the learner's concept notes (`30-concepts/`), ideally at level 3 or higher (check with `pkb_get_concept`).
   - **Target Domain**: The new concept the learner is attempting to master.
3. **Explicit Boundary Identification (Analogy Breakdown)**:
   - Every analogy breaks down. Failing to warn the learner about the limits of an analogy causes subtle overgeneralization and conceptual debt. The agent must always state where the mapping ceases to hold.

---

## Tool Execution Flow

1. **Discover Base Candidates**:
   Invoke `pkb_bridge_concept(target_concept="...", domain="...")` to find candidate base notes (hybrid keyword + vector search over the vault).
   Search results match wording, not structure. Also search for the target's underlying mechanism stated in plain, domain-free words (e.g. "fixed-capacity consumer forces producer to slow down") with `pkb_search(query="...", top_k=10)`, then judge structural fit yourself.
2. **Inspect Prior Knowledge**:
   Call `pkb_get_note(path_or_title="...")` on candidate base notes to verify the learner's exact formulation and depth of understanding.
3. **Select Best Structural Fit**:
   Select the base note that shares the highest relational systematicity with the target concept.

---

## Output Template

When presenting the analogy to the learner, format the response as follows:

```markdown
### Conceptual Bridge: [Target Concept] via [Base Concept]

#### 1. Core Relational Invariant
[State the deep structural principle shared by both systems in 1–2 sentences.]

#### 2. Structure-Mapping Alignment
| Dimension | Base Domain: [[Base Note]] | Target Domain: [Target Concept] |
|---|---|---|
| **Core Entity A** | [Entity in Base] | [Aligned Entity in Target] |
| **Core Entity B** | [Entity in Base] | [Aligned Entity in Target] |
| **Key Relational Law** | [Relational dynamics in Base] | [Relational dynamics in Target] |
| **Constraint / Failure Mode** | [Failure mode in Base] | [Failure mode in Target] |

#### 3. Surface Attributes to Ignore
- [Detail superficial features present in the base that DO NOT apply to the target.]

#### 4. Where the Analogy Breaks Down (Boundary Conditions)
- [Detail the exact physical, mathematical, or architectural boundary where this mapping terminates.]

#### 5. Socratic Check Question
[Pose one targeted question asking the learner to transfer a causal prediction from the base domain to the target domain.]
```

---

## Inverted LLM Wiki Constraint
- Do not write the analogy into a concept note in `30-concepts/`. If the learner adopts the bridge, record it with `pkb_link(source, "related", target, reason)`.
- Present it in the conversation or append it as a critique/suggestion block using `pkb_append_critique` if the learner has already drafted an initial note.
