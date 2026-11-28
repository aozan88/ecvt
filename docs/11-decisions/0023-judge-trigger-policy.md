# ADR 0023 — The judge keeps checking invariants a rule pass cannot see

**Status:** Accepted (Ozan, 2026-11-28)
**Date:** 2026-11-28
**Context:** ADR 0022 found the judge running on every scenario and costing about
half of a chain run: `needs_judge` also fires on a rule PASS when the scenario states
invariants, and a03 writes invariants on all of them. The obvious cut is to judge
only rule FAIL / INCONCLUSIVE. Measured on wallet-api, wallet plugin, 10 fresh runs
a side, 2026-11-28:

| Policy | Catch rate (min / median / max) | Cost / run | Judge cost | Judged |
|---|---|---|---|---|
| `invariants` (today) | 6 / 7 / 9 | $0.0075 | $0.0039 | 14 of 14 |
| `fail_or_inconclusive` | 6 / 8 / 9 | $0.0063 | $0.0028 | 9.5 of 14 |

Catch rate holds and a run costs 16% less — less than half, because most scenarios
fail a rule and are judged either way. But a06's own eval falls from 100% to 87%
(39/45): ev-j02 and ev-j04 are scenarios whose rules pass while their invariant was
never read (no balance probe, an unread figure). Without the judge the scenario is
reported as a **pass** for a claim nobody checked. Catch rate counts failures, so it
cannot see this.

**Decision:** `invariants` stays the default. `fail_or_inconclusive` ships opt-in
(`ECVT_JUDGE_ON`), and `run.json` records `judge_policy`, for runs where cost matters
more than an unverified pass, e.g. large regression sweeps.

**Consequences:** no change in today's results or cost. The cheaper policy is one
variable away and measured. Narrowing the default later needs a verdict for "rules
passed, invariant unchecked" other than pass (e.g. `inconclusive` without a model
call), measured against both a06's eval and the catch rate.

**Alternatives Considered:**
- Narrow by default — rejected: a pass that verified nothing is worse than its cost.
- Judge only invariants the probes can answer — needs a03 to link probes to
  invariants; a larger change.
