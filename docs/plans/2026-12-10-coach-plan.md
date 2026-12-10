# Plan: A Pace Coach, and a Cultivation Theme

**Date:** 2026-12-10
**Status:** Future phase, not started. Build after 3–4 weeks of real use, when there is a pace to measure.
**Builds on:** the vault's history (one dated commit per change), reviews (`50-reviews/`), levels, `pkb_wrapup`

---

## 1. Why

Self-paced learning has no outside signal for "is this fast enough?". The learner wants one: not a deadline, but an honest answer to "at this pace, when will I be ready?", and what's slowing them down.

## 2. What it needs first

1. **A target.** "Ready to be a developer" must become a map: a goal area with the level needed on each concept (e.g. a backend roadmap, every concept at level 3, "can use it"). Concepts already carry `goal: true`; a target adds the required level per concept or per area.
2. **Data.** About 3–4 weeks of real use. Before that, a projection is noise and must say so instead of giving a date.

## 3. What the coach reports

| Signal | From |
|---|---|
| Pace: concepts reaching their target level per week (recent weeks weighted more) | level changes in git history |
| Remaining: concepts below target in the goal map, weighted by how far below | the concept map |
| Projection: "about 40 to go at ~3 a week: around May", with a range, not a single date | pace and remaining |
| Consistency: days with a review, streaks, missed days | review events |
| Consolidation: new concepts met vs concepts reaching level 2+ (adding faster than keeping?) | levels and `met_on` |
| Bottlenecks: concepts failed repeatedly, foundations blocking many others | reviews, `requires` links |

Rules:
- A projection, never a verdict. Show the assumption ("if the last 4 weeks' pace holds") and a range.
- No projection until there are enough weeks of data; say how many are needed.
- Suggest one change at a time (e.g. "3 questions a day is fine; the bottleneck is Docker, which 6 concepts need").
- It never sets the pace. The learner chooses; the coach reports.

Likely shape: `pkb_pace(goal, weeks)` returning the table above, a section in `pkb_wrapup`, and a panel on the dashboard.

## 4. Cultivation theme (a skin, later)

A presentation layer over the same data, inspired by Chinese cultivation stories. It renames and decorates; it changes no rules.

| pkb | Theme |
|---|---|
| Levels 0–5 | Realms (e.g. mortal → Qi Condensation → Foundation Establishment → Core Formation → Nascent Soul → ...) |
| Level up | Breakthrough |
| Daily review streak | Cultivation days |
| Foundations (`requires`) | A foundation that must be solid before the next realm |
| A failed level check | Unstable foundation: consolidate before advancing |
| Pace projection | Projected breakthrough |

Optional: on/off in config, shown in the dashboard, the phone review page and wrap-ups. Names to be chosen with the learner.

## 5. Open decisions

1. The target: which goal map, and which level counts as "ready" (3 for most, 4 for core topics?).
2. Pace unit: concepts at target per week, or weighted by concept size (hubs count more)?
3. Theme names, and whether wrap-ups for a mentor use the theme or plain names.
