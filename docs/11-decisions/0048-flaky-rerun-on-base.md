# ADR 0048 — Flaky separation re-runs a scenario on the base; it does not retry a received response

**Status:** Proposed (decided in M9, with the flaky task)
**Date:** 2026-12-11
**Context:** M9 separates flaky scenarios from real regressions (Master Plan v8 § 4).
The obvious method, "re-run what failed", reads at first like a break of ADR 0006
(Accepted): *HTTP status codes (incl. 500) are never retried — they are the
observation*, and *retry must not mask idempotency bugs*. Both rules exist for good
reason. A retry inside one execution hides a real 500 behind a later 200, and a
replayed non-idempotent request can change the target twice.

**Decision (proposed):**
- **ADR 0006 stands inside an execution.** a05 still never retries a received
  response; a scenario's verdict is its first observation.
- **Flaky detection is a separate, recorded step after the run,** not a retry: a
  scenario whose verdict changed between base and head (a07 `newly_failing`) is
  re-run *k* times on the **base** (default *k* = 3, `flaky.reruns` in `ecvt.yaml`).
  If the base's own verdicts disagree, the scenario is `flaky` and is reported
  apart from regressions; its head verdict is never replaced.
- **Only scenarios marked idempotent are re-run** (GET / HEAD / OPTIONS, or a scenario
  with a setup / teardown pair from M8-T5). A non-idempotent scenario without that pair
  is reported `flaky_unknown`, not re-run.
- **Prod is excluded** (M8-T4): no flaky re-run on a `prod` target.
- **Each re-run is its own execution record** with `rerun_of` and is written to the audit
  (ADR 0046); its cost is counted.

**Consequences:** A real 500 still shows on the head; flakiness becomes a label beside
it, with evidence (base verdicts 2 / 3). The cost is *k* extra base executions per
changed verdict, bounded by the budget (M8-T10). Whether ADR 0006 needs an amendment
line ("a recorded base re-run is not a retry") is decided with this ADR.

**Alternatives Considered:**
- Retry on the head until it passes: rejected. Masks real failures; breaks ADR 0006.
- Mark flaky by history only (past runs): useful later; too few runs per scenario now.
- Re-run everything twice: rejected. Doubles cost and replays non-idempotent requests.
- Supersede ADR 0006: rejected. Its rule is still right inside one execution.
