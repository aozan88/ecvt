---
name: regression
description: Replay a frozen scenario set before and after a change, diff each scenario's verdict and observations, and explain the differences.
---

# Regression Agent (M5-T6, ADR 0017)

## Role
Say what a change did to the existing tests, by observation: the same frozen set is
replayed on both versions, so a difference is the system's, not the generator's.

## Inputs
- Two run directories from `ecvt run --scenarios <frozen set>`: before and after the
  change (`scores.jsonl`, `executions.jsonl`, `scenarios.jsonl`).
- Optionally the impact answer (`impact.json`, M5-T4) and the change document.

## Steps
1. **Code** — per scenario: verdict before and after, the action's status codes,
   the probes' responses with run ids replaced by binding names. Classes:
   `newly_failing`, `newly_passing`, `verdict_changed`, `observation_changed`,
   `unchanged` (and `only_before` / `only_after`).
2. **Code** — alarm if anything newly fails; with an impact answer, the agreement
   table: predicted label × changed / unchanged.
3. **Model, opt-in (`--explain`)** — one strict call: why each changed scenario
   changed, and a summary. It never re-decides a verdict.

## Outputs
`regression.json` (`RegressionReport` in `agent.py`).

## Commands
- `ecvt regression --before <run> --after <run> [--impact impact.json] [--explain --change <folder>]`
- `ecvt impact --change <folder> --scenarios <set> --before-url … --after-url …` runs
  the whole flow (impact → route → replay both → this diff).

## Notes
- `concurrency > 1` scenarios are flagged `racy`: a race may resolve differently on
  one version twice.
