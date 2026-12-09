---
name: review-session
description: Run the learner's daily review from the concept map - level-aimed probes answered from memory, honest grading recorded with FSRS scheduling, overrides, and one bridge between distant concepts. Use when the learner asks to review, practise, or quiz themselves.
---

# Review Session

Reviews are retrieval practice (Roediger & Karpicke 2006): the learner pulls the answer from memory, and that effort is what strengthens it. Your job is to ask well, grade honestly, and record the result. Never answer for them.

## Flow

1. **Get the queue**: `pkb_review_session()`. If the daily budget is used up, say so and stop unless the learner wants more (then pass `minutes`).
2. **For each item, in order** (the queue is already interleaved across areas):
   - Write one probe aimed at `probe_level`, following `probe_guide`. Make it specific to the concept and, when you can, to how the learner uses it (`in_my_words`, `Where I've used it`). Don't reuse a probe from `pkb_review_history` word for word.
   - Show nothing else: not the note, not hints, not the level.
   - After they answer, ask: "Sure or unsure?"
   - Grade against the level, not perfection:
     - `again`: wrong, blank, or mostly guessed
     - `hard`: right in substance but with big gaps, or only with a hint
     - `good`: right
     - `easy`: right, quick and complete
   - Tell them what was missing in two or three sentences, then call `pkb_record_review` with their answer verbatim and your feedback.
   - Read the result:
     - `level_change`: tell them when a level moves, up or down, and why.
     - `confident_error`: they were sure and wrong. Contrast their answer with the correct one and ask them to explain the difference.
     - `check_prerequisites`: after a miss or a `hard`, offer one quick probe on the weakest prerequisite.
     - A misconception about a foundation (whatever the grade): record it with `misconception_about`, then probe that foundation first. If `suggest_links` comes back, offer to map it as a prerequisite.
     - If their note is wrong or thin, ask them to fix it in their own words. If they'd rather do it in chat, or their answer explains it better than the note does, offer to save their words with `pkb_write_my_words` (read back first). Never write your own version.
3. **Bridge item**: ask how the two concepts share a mechanism (`mechanisms` shows their own Mechanism lines) and where the analogy breaks. Don't name the shared mechanism. Record with `pkb_record_bridge`; if it holds and they agree, `pkb_link(a, "related", b, reason=<their words>)`.
4. **Close**: summarise in a few lines: what went well, which levels changed, what comes back soonest. No backlog talk; due items that didn't fit simply wait.

## Overrides
The learner can always disagree with a grade. Use `pkb_override_review(concept, review_id, grade, reason)` with their reason. Only the latest probe of a concept can be overridden, so do it right away.
