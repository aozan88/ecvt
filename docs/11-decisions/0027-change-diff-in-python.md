# ADR 0027 — Change ingestion v1 diffs OpenAPI and config in Python, no external tool

**Status:** Accepted (Ozan, 2026-12-03)
**Date:** 2026-12-02
**Context:** M5-T3 turns a change into a typed change record (ADR 0026). The ROADMAP
named a ready diff tool, e.g. oasdiff, for the OpenAPI side. oasdiff is a Go binary:
the clean clone, CI and every contributor would need it, and ECVT has kept to
Python plus `requirements.txt` so far. Its rule set (hundreds of breaking-change
checks) also exceeds what M5 needs. M5's benchmark changes are ones we author
(M5-T1: two API, two config, one business rule), so the shapes a diff has to read
are known before any code is written.

**Decision:** a minimal diff in Python, in `ecvt/`, with no new dependency.
- **OpenAPI:** compare two `openapi.json` files and emit one record per change in
  path or operation (added, removed), parameter (added, removed, `required`), schema
  field (added, removed, type, `required`, `enum` values). `$ref`s are resolved
  before comparing.
- **Config:** a key-by-key diff of two YAML or JSON files: added, removed, value
  changed (old and new value kept).
- **Record:** `{kind, element, change, before, after}`, where `element` names a
  DomainModel element (endpoint, field, rule) so the impact mapper can look it up.
- Anything outside this scope is reported as `unsupported`, never dropped silently.
- A business-rule change (and M6's schema, decision and integration documents)
  takes the LLM path of change ingestion, not this diff.

**Consequences:** the clone stays Python-only and M5-T3 is offline, unit-tested and
deterministic, which is what the selection scores need (ADR 0026: `invalidated` and
`rerun` are scored without a judge). The diff misses what it does not model (e.g.
`oneOf` changes, response headers, security schemes): the `unsupported` count shows
how often that happens. oasdiff can come later as an optional adapter that emits
the same record, if real targets (M6 IKYS) need it.

**Alternatives Considered:**
- oasdiff as a required tool — rejected for v1: a Go binary in clone and CI for
  changes we write ourselves.
- An OpenAPI diff library from PyPI — rejected for now: a dependency for a small
  diff, and its output would still need mapping to our record.
- The LLM reads both specs — rejected: non-deterministic where a rule decides.
