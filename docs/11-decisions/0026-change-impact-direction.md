# ADR 0026 — Change Impact: M5–M7 measure what a domain change breaks

**Status:** Accepted (Ozan, 2026-12-02)
**Date:** 2026-12-02
**Context:** ECVT's real question is not "what bugs does this system have today?"
but "the domain changed — which of our scenarios are now invalid, which must be
re-run, and which new edge cases does the change call for?" Systems that matter
change every week: an API field, a database column, a config flag, a business
decision, an integration document. Etap 1 through M4 measured the static question
on one frozen target: wallet-api with ten seeded defects, catch rate judge-graded
(median 6 of 10, n = 20). That was the right first benchmark, but it never changes,
so it cannot tell whether ECVT follows a change. A test suite that does not follow
change is wrong a week after it is written.

**Decision:** from M5 to M7 the primary measurement is change-sensitive.
- **Input:** a scenario set plus one change, one of five kinds: API (OpenAPI diff),
  database schema, configuration, business decision, integration document.
- **Output:** every existing scenario classified as `invalidated` (its premise no
  longer holds), `rerun` (still valid, but touches what changed), or untouched, and a
  list of `new` scenarios the change requires.
- **Ground truth:** each benchmark change ships with the labelled answer, written
  before any run and never shown to an agent (principle 3).
- **Metric:** precision and recall per class, judge-graded where a `new` scenario
  must be matched to the labelled one, n ≥ 10 per arm (ADR 0025).
- **Baseline:** a single Claude Code + Opus session given the same scenario set and
  change, as in M4-T6.

Static catch rate stays as a regression check (ADR 0017's frozen set), no longer
the headline.

**Consequences:** a02's DomainModel gets a second job: as a traceability index from
domain elements (entity, field, rule, operation) to the scenarios that depend on them
— see the note on ADR 0012. Benchmark changes have to be authored with their answers,
which is the main new cost. This updates ADR 0017's role table (ROADMAP): two new
roles in code plus one LLM step (change ingestion: diff → typed change record;
impact mapper: change → DomainModel element → scenarios, with a reason), a03 gains a
delta mode for `new` only, a07 diffs before/after runs, and a04 Acceptance moves to
v2.x. Figures from M5 on are change-impact figures and say so.

**Alternatives Considered:**
- Keep static catch rate as the headline — rejected: it cannot see change.
- Regenerate every scenario on every change — rejected: no signal of what changed,
  and the run-to-run spread (4–7 of 10) hides the change.
- Classify by text diff alone, without a domain model — kept as an arm to measure,
  not assumed better or worse.
