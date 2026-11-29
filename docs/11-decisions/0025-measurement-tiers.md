# ADR 0025 — Four measurement tiers: cheap on every PR, thorough between phases

**Status:** Accepted (Ozan, 2026-11-29)
**Date:** 2026-11-29
**Context:** M4 spent most of its API budget on measurement and learned three things
from it. A run's catch rate spreads 4–7 of 10 on unchanged code (n = 20), so a claim
from five runs can be a lucky draw: the baseline's "7, above Claude Code" became "6,
the same" at n = 20. `report.md`'s catch rate attributes by endpoint and category and
reads about one defect high against a judge (M4-T6). And the thorough runs are not
free: a gate costs ~$0.45 and 16 minutes, a three-arm baseline ~$2.5. Measuring
everything on every change is unaffordable; measuring only at the end hides which
change moved the number. ROADMAP principle 2 sets sample sizes but not when to measure.

**Decision:** four tiers, each with a trigger, a scope and a budget.

| Tier | When | What runs | Cost · time |
|---|---|---|---|
| 1 · Every PR | automatically, every push | `ruff`, `pytest` (offline); from M5-T2 also a07's replay of the frozen scenario set, rules only | $0 · ~2 min |
| 2 · Decision PR | a PR that changes a model, prompt, schema or policy | the changed agent's eval (`--runs 3`, ≥ 80%) and an A/B of that one change, n ≥ 10 an arm | $0.1–0.5 |
| 3 · Phase gate | once per milestone, before its tag | `gates/Mx.yaml` re-runs the measurement: 10 runs per path, judge-graded | ~$0.5 · ~20 min |
| 4 · Stage benchmark | once per stage (Etap), or when a03's model or prompt changes materially | baseline arms and model matrix, n ≥ 10 per arm for any comparison | ~$2–3 |

Two rules hold across tiers:
- **Any figure quoted outside a run directory** (README, landing page, CHANGELOG,
  ADR, a post) is judge-graded and states its n and range. `report.md`'s heuristic
  stays a per-run aid.
- **A comparison needs n ≥ 10 on each side** (principle 2); five runs a side may
  explore, not conclude.

Each tier records its spend: run.json per run, the CHANGELOG `Measured` entry per
tier 2–4 measurement.

**Consequences:** most PRs cost nothing to check; the money goes to decisions and
phase boundaries, where a number is quoted. A regression between gates surfaces only
if tier 1 or 2 catches it — tier 1's frozen-set replay (M5-T1/T2) is what closes that
gap. Tier 4 at n ≥ 10 per arm roughly doubles M4's baseline cost; claims made without
it are labelled exploratory.

**Alternatives Considered:**
- Full measurement on every PR — rejected: ~$0.5 and 20 minutes a PR.
- Measure only at gates — rejected: a gate that fails cannot say which change did it.
- Heuristic catch rate for public figures — rejected: shown one defect high (M4-T6).
- Fixed sample size for all tiers — rejected: a PR check and a public claim need
  different confidence.
