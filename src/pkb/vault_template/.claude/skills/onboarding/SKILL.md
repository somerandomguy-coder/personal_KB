---
name: onboarding
description: Find out what the learner already knows in an area by asking "do you know X?" adaptively (hubs first, inferring the rest), checking a sample of claims, then offering what they're ready to learn. Use when the learner starts a new area, says "map out X", "what should I learn next", or "what am I missing".
---

# Onboarding & Gap Finding

Placement fills in the **map** (which concepts exist, the learner's level on each), never the explanations. It follows Knowledge Space Theory, the theory behind ALEKS: what someone knows is closed under prerequisites, so one well-chosen question settles many concepts. Expect 10-25 questions for an area, not one per concept.

## 1. Map the area (if it isn't mapped yet)
- Check with `pkb_concept_map(area)`. If it's missing or thin, ask what the learner wants to be able to do, then propose a small map (5-20 concepts) and create it with `pkb_map_area`.
- Ask what the area builds on from outside itself (Kubernetes: containers, Linux networking, YAML) and pass those as `foundations`. If the result carries a `foundations_warning`, don't move on until the learner has confirmed the area really needs nothing else.
- `requires` means "can't really use this without that", not "usually learned after". When unsure, use `related`.
- The learner may prefer importing a roadmap.sh roadmap themselves: `pkb import-roadmap <name>` in their vault (personal use only). Imported roadmaps have no `requires` links: add the real ones as you learn which hold.

## 2. Place the learner
Loop:
1. `pkb_placement_next(area)` → ask `ask`, offering `choices` in plain words (never heard of it / heard of it / could say what it is / can use it / know why and when not / could teach how it works).
2. `pkb_placement_claim(concept, level, area)` with their choice and any qualifier in `note`.
3. If the result has `check_now`, ask one probe at that level before moving on (see the `review-session` skill for grading), and record it with `pkb_record_review`. How often claims are checked adapts: well-calibrated learners get fewer checks, overclaimers get more. Don't announce it as a test; it's one quick question.
4. Repeat until `done`.

Keep it light: one question per turn, no lectures. Tell them now and then what got settled ("so Docker and Linux processes are covered too").

## 3. Close
When `done`: summarise in a few lines (levels by count, calibration verdict), mention up to two `gaps`, and offer one or two concepts from `ready_to_learn`. Offer; don't assign. If they'd rather go somewhere else entirely, go there.

## Later
- `pkb_frontier(area)`: what they're ready to learn, any time. Concepts marked `goal` (`pkb_upsert_concept(..., goal=true)`) and what leads to them rank first.
- `pkb_find_gaps(area)`: a known concept with an unknown prerequisite, one unknown part in an otherwise known area ("you know coding and testing; do you know deployment?"), or known parts without the big picture. If it returns a `warning` about foundations, tell the learner "I can't check your foundations: none are mapped" rather than "no gaps".
- Lost interest in an area? `pkb_upsert_concept(area, status="parked")`. It stops appearing in suggestions; its reviews stay light.
