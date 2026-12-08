# ADR 0031 — Nothing that costs the owner money starts unless a setting allows it; measurement sizes are settings

**Status:** Accepted (owner, 2026-12-08: every paid run since M5 went through `spend.*` / `ECVT_ALLOW_MEASUREMENT`; G5/G6 paid checks SKIP with spend off)
**Date:** 2026-12-03
**Context:** ECVT is public, and its page is open to whoever reaches it. Every `POST /runs`
from that page, and every measurement script run with the owner's key, spends the
owner's API budget. A token keeps strangers off a server but not the owner's own
page from being clicked, and measurement sizes (n per arm, the Opus session cap)
were constants: a development run cost as much as a live one. The owner wants the
spend switched off by default, development counts now (Opus injection n = 2), live
counts later (n = 3), with no code change between them.

**Decision:** `ecvt/settings.py`, read from `ecvt-settings.yaml` (committed defaults),
then `ecvt-settings.local.yaml` (gitignored), then `ECVT_ALLOW_PAGE_RUNS` /
`ECVT_ALLOW_MEASUREMENT`.
- **`spend.page_runs`** (default off): `POST /runs` answers 403 and the page says the
  server is read-only; history, reports and change flows stay readable. Read on every
  request, so turning it off needs no restart.
- **`spend.measurement`** (default off): the paid parts of every measurement script
  refuse to start — `change_benchmark.py` (`ecvt`, `opus` arms, judge), `route_benchmark.py`
  with a model, `baseline.py`, `n_run.py`, `measure_a03.py`, the eval runner outside
  `--skip-judge` / `--check-only`. Free parts (walk arm, offline checks) still run.
- **`measurement.*`**: runs per arm (`change.runs`, `injection.ecvt_runs`,
  `injection.opus_runs` = 2), the Opus session cap, and `max_usd`, after which one
  invocation stops. `--runs` still overrides.
- A misspelt key is refused, not ignored. The `ecvt` CLI is not gated: whoever runs
  it pays with their own key.

**Consequences:** a fresh clone or a public page spends nothing. The owner turns
spend on per machine (local file or variable) for the duration of a measurement.
The API key itself stays out of these files (environment only). Tests that drive a
paid path set the variable explicitly.

**Alternatives Considered:**
- Token only — rejected: it guards who calls, not whether a call may cost.
- A spend cap in the provider console only — kept as the outer limit, but it stops
  everything at once and says nothing about which run was meant.
- Command-line flags for counts — rejected: easy to forget; a setting is reviewed once.
