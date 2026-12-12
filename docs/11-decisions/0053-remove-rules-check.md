# ADR 0053 — The change router's open-case check (`rules+check`) is removed (amends ADR 0043)

**Status:** Accepted (2026-12-12, by the owner after #162)
**Date:** 2026-12-12
**Context:** ADR 0043 kept one model call beside the rules: the open-case check. It
asked "does the change document leave a reached scenario's case open?" and was capped
by `router.max_usd`. M7-B made it opt-in. Measured on the wallet's 8 changes, n = 10
(`docs/09-evaluation/change-impact-m7.md`):

| | rules | rules+check | always `generate_delta` |
|---|---|---|---|
| M7-B, mean / 8 | 6.0 | 5.5 | 7.0 |
| M7-C, mean / 8 | 6.0 | 4.0 | 7.0 |
| M7-C, c3 found (the one open change) | 4 / 10 | 7 / 10 | 0 / 10 |
| M7-C, $ for 10 runs | 0 | 0.096 | 0 |

The check found c3 more often, but it asked a person on changes the document settles:
c2 in 10 runs, c1 in 9, c6 in 8 and c8 in 6. It lost to both baselines twice.
ADR 0043 named IKYS as its next test. IKYS's truth has no expected route.

**Decision:**
- **`rules+check` goes.** The following are removed:
  - in code: `route_with_check`, its prompt and tool, the cost estimate,
    `--router rules+check` (`ecvt route`, `ecvt impact`), the `router.max_usd` setting
    and the benchmark's `check_wins`;
  - the check's tests.
- **The router is `rules` alone:** code, $0, no model call.
- **An older `route.json` still reads.** `RouteDecision` keeps `router: rules+check`,
  `check` and `open_cases` for reading only; nothing writes them.
- `route_benchmark.py` keeps scoring the rules beside the constant, so a future router
  has a baseline to beat.

**Consequences:**
- Routing a change is free and deterministic, given the impact.
- One less prompt reads the change document. That is one less injection surface
  (ADR 0030, 0052).
- "Must a person decide?" is still answered by the impact's `ambiguous` label. That
  label asked on c3 in 4 of 10 M7-C runs. This is the router's known limit (README).
- A check can return only through a new ADR, with a measurement that beats both
  baselines. The removed code stays in git history (M7-C, #139).

**Alternatives Considered:**
- **Keep it opt-in until IKYS tests it (ADR 0043):** rejected. IKYS has no labelled
  route to score it against. The wallet result does not need a second system to read.
- **Tune the check's prompt to stop asking on c2:** rejected. That fits 8 changes, the
  trap ADR 0043 named for the `ambiguous` label.
- **Make the check the only path to `ask_human`:** rejected. It lost the routes the
  rules got right (M7-C: `generate_delta` right in 33 of 70, against 56 for the rules).
