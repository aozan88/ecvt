# ADR 0022 — ADR 0009 revisited with measured cost

**Status:** Proposed (M4-T4, 2026-11-28)
**Date:** 2026-11-28
**Context:** ADR 0009 chose the Messages API for subagents and the Agent SDK for the
Manager, and expected the judge to run "only where rules are inconclusive". M4-T4
asked to check both against `model_usage`, which turned out to be empty in every
run.json (the SDK's rows are camelCase); fixed in this change. Measured on
wallet-api, wallet plugin, 2026-11-28:

| Run | Total | Manager | Stages |
|---|---|---|---|
| Agent loop (1) | $0.0995 | $0.0866 — Sonnet $0.0851, Haiku adapters $0.0016 | $0.0129 |
| Planner on Haiku (1, M4-T3) | $0.0227 | $0.0002 | $0.0225 |
| Chain (5) | $0.0077 median | — | judge 54% (52–56%), 14 of 14 judged |

The loop's Sonnet spend is mostly its harness context re-read every turn (111k cache
reads, 14k cache writes for one run).

**Decision:**
- **Subagents stay on the Messages API** — confirmed; their cost is the work.
- **The Manager's Agent SDK loop is not a production path.** It costs ~87% of a
  run to do what the planner (ADR 0020) does for $0.0002. It stays as
  `--manager-mode agent` for comparison and demonstration only.
- **The judge's trigger is not what ADR 0009 assumed.** `needs_judge` also fires on
  any scenario with invariants, and a03 writes invariants on every scenario, so the
  judge runs on all of them and is half of a chain run. Behaviour is unchanged
  here: narrowing it trades catch rate for cost and needs its own n ≥ 10
  comparison before any change.
- **An abandoned stage stops spending:** `ecvt.llm.STOP` is checked before every
  model call; the agent loop sets it on a tool-call timeout, and a06 cancels queued
  judgements once one fails.

**Consequences:** run.json now carries `manager_model_usage` and `usage.by_stage`,
so these numbers can be re-read on any run. ADR 0009's "judge only where
inconclusive" lever is shown not to be in effect.

**Alternatives Considered:**
- Drop the agent loop — rejected in ADR 0020; it stays opt-in.
- Judge only on rule FAIL / INCONCLUSIVE now — deferred to a measured comparison.
