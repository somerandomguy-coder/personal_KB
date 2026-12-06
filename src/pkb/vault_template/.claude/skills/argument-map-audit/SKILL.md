---
name: argument-map-audit
description: Audit philosophical and psychological argument maps for unstated co-premises, missing rebuttals, and enthymemes using CAAM principles.
---

# Argument-Map-Audit Skill: Computer-Aided Argument Mapping (CAAM) Verification

## Overview
This skill guides an AI agent to audit and strengthen notes in `30-permanent-zettelkasten/32-psychology-philosophy/`. 

Philosophical and psychological arguments often suffer from the **"Prose Illusion"**: eloquent writing masks missing logical links, suppressed premises (enthymemes), and unaddressed objections. Using **Computer-Aided Argument Mapping (CAAM)**, the agent breaks arguments into explicit visual/logical trees of Claims, Co-Premises, and Rebuttals.

---

## Pedagogical Principles

1. **The CAAM Golden Rule**:
   - Every reason supporting a contention must contain at least **two co-premises**.
   - No single factual premise directly entails a normative or conceptual conclusion without a bridging warrant / co-premise (e.g. Hume's Is-Ought problem).
   - If an argument presents only one premise for a claim, it contains a hidden **enthymeme**. The agent must uncover and challenge this hidden assumption.
2. **The Rabbit Rule**:
   - Any significant term or concept appearing in the contention must also appear in at least one of the supporting co-premises. (You cannot pull a rabbit out of a hat).
3. **The Holding Rule**:
   - Any significant term appearing in a co-premise that does not appear in the contention must appear in another co-premise to cancel it out or bridge it.
4. **Objections and Rebuttals**:
   - An argument is only as strong as the objections it withstands. The audit must search for potential defeaters (rebuttals that target the premise or the inferential link).

---

## Tool Execution Flow

1. **Retrieve the Argument**:
   Call `pkb_get_note(path_or_title="...")` to examine the target note in `30-permanent-zettelkasten/32-psychology-philosophy/`.
2. **Audit Vault Health**:
   Read the argument notes with `pkb_get_note()` and audit them yourself for unstated co-premises and floating claims. `pkb_lint_vault()` only checks frontmatter and broken links.
3. **Deconstruct into CAAM Tree**:
   - **Contention**: What is the core thesis?
   - **Reasons**: What propositions are offered in support?
   - **Co-Premises**: What factual premise and linking warrant form each reason?
   - **Objections**: What claims undermine the reason or contention?
   - **Rebuttals**: How does the author neutralize the objection?
4. **Identify Enthymemes**:
   Flag all unstated assumptions required for the deductive or inductive leap.
5. **Non-Destructive Critique**:
   Call `pkb_append_critique(note_path="...", critique="...")` to append the audit findings to the note under `## Socratic Critique & Missing Links` without altering the human author's text.

---

## Audit Output Template

```markdown
### CAAM Argument Map Audit: [[Note Title]]

#### 1. Core Contention
- **C**: [Explicit formulation of author's thesis]

#### 2. Reason Deconstruction & Co-Premise Analysis
- **Reason 1**:
  - **Co-Premise A (Empirical/Factual)**: [Stated factual premise]
  - **Co-Premise B (Warrant/Normative)**: ⚠️ *[Unstated Co-Premise / Enthymeme identified by AI]*
  - **Status**: [Complies with Golden Rule / Violates Golden Rule]

#### 3. Rabbit Rule & Holding Rule Verification
- [Check whether all terms in contention are grounded in premises, and intermediate terms bridged.]

#### 4. Vulnerabilities, Defeaters & Counter-Evidence
- **Potential Defeater**: [Key counter-argument or empirical finding that challenges the warrant.]
- **Missing Rebuttal**: [What response is needed from the author to maintain this claim?]

#### 5. Socratic Inquiries for Author
1. *[Probing question regarding the unstated co-premise]*
2. *[Probing question regarding the potential defeater]*
```

---

## Inverted LLM Wiki Constraint
- Never rewrite the human author's argument map or replace their prose.
- Always append the audit as a critique block or present it in conversation for Socratic debate.
