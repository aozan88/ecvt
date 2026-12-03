# ADR 0024 — Run traces leave as OTLP; Langfuse is one receiver

**Status:** Accepted (Ozan, 2026-12-03)
**Date:** 2026-11-29
**Context:** M4-T7 asks for per-run observability. Until now a run told what it
cost and how long it took only through `run.json` totals: which call was slow,
which stage retried, what one judge call cost were invisible. Ozan chose a
self-hosted Langfuse over plain files or the OpenTelemetry SDK. Two constraints
held: ECVT must not depend on Langfuse to run (rule 5: domain-agnostic core; a
tracing backend is a choice of the operator, not of the toolkit), and tracing
must not change what a run measures.

**Decision:** ECVT emits OpenTelemetry spans and nothing Langfuse-specific beyond
one advisory attribute (`langfuse.observation.type`).
- `ecvt/tracing.py`, stdlib + `httpx` (already a dependency): a run is one trace,
  run → stage → scenario / model call. Model calls carry the GenAI semantic
  attributes: model, tokens (input includes cached tokens, as OTel counts them),
  `gen_ai.usage.cost` from `config/pricing.json`, attempt, finish reason.
- Off unless `OTEL_EXPORTER_OTLP_ENDPOINT` is set (standard OTel variables,
  headers from `OTEL_EXPORTER_OTLP_HEADERS`). Exported once, when the run's root
  span ends: POST as OTLP/HTTP JSON and `trace.json` in the run directory. An
  export failure is printed, never raised.
- No prompt or response text in spans: they carry target-system output
  (principle 4) and, from M6, possibly personal data.
- `setup/langfuse/`: a trimmed compose file (Langfuse v4, every port on
  127.0.0.1, telemetry off, secrets only from a git-ignored `.env`).

Verified 2026-11-29 against Langfuse 4.88.0: chain and Manager runs arrive as
one trace each, sessions group an `n_run.py` label, and Langfuse's cost equals
`run.json` to the sixth decimal.

**Consequences:** per-call latency, retries and cost are visible in a UI, and
across runs by session. No new Python dependency; a run without a collector is
unchanged. Langfuse itself is heavy (six containers, ~6 GB of images); it is a
development tool, not part of ECVT. The Manager's agent mode (SDK loop) shows
stage spans but not the SDK's own model calls; the default planner mode is
fully traced. Catch rate is computed after the run and is not on the trace.

**Alternatives Considered:**
- Langfuse Python SDK — rejected: a vendor dependency in the core for what OTLP
  already carries.
- OpenTelemetry SDK (`opentelemetry-sdk`) — not needed for ~50 spans a run that
  are exported once; can replace `tracing.py` later without changing attributes.
- `trace.json` files only — no cross-run view; kept as the fallback output.
- Langfuse v3 — tried first; its UI announces end of feature updates.
