# ADR 0049 — a04's role: validate criteria against run results (supersedes ADR 0017's "a03 mode" row)

**Status:** Proposed (decided at the start of M11, before any a04 code)
**Date:** 2026-12-11
**Context:** ADR 0017 (Accepted, 2026-11-29) set a04 Acceptance as "a03 mode + report
code": its model writes *which scenarios test which criterion*; code builds a coverage
table per criterion id. It was then deferred (ROADMAP Etap 2: "v2.x"). Master Plan v8
gives a04 a different job in M11: acceptance criteria become `criterion` graph nodes
(change → criterion → scenario), and **a04 validates each criterion against the run's
result: `met` / `not_met` / `unknown`, quoted**. That is a verdict, not a mapping, and
it reads results that do not exist when a03 writes scenarios. The two cannot both be
a04's definition; ADR 0017's body is Accepted and is not edited.

**Decision (proposed, M11 decides):**
- **Mapping is code + a03.** Criterion sources (Gherkin, plain-text AC, Jira / Boards
  import) become `criterion` nodes; a03's acceptance mode writes scenarios that trace
  to a criterion id (`traces.criteria`), as ADR 0017 intended.
- **a04 is one strict LLM step after evaluation.** Input: one criterion's text and the
  scenarios tracing to it with their verdicts and evidence (fenced, ADR 0030). Output per
  criterion: `met` | `not_met` | `unknown`, with a verbatim quote from the criterion and
  scenario ids as evidence. Code checks the quote and the ids.
- **Code decides when it can:** no scenario traces to the criterion → `unknown` without a
  call; every traced scenario failed on a check the criterion names → `not_met` by rule.
- **Open for M11:** AC format, eval id prefix `ac-`, a03 acceptance-mode quota, and
  whether a04 sees a06's judge reasoning.
- **Gate:** a04 eval ≥ 80 %; criterion selection n = 10 (Master Plan v8, M11).

**Consequences:** Supersedes only ADR 0017's a04 row; the other rows stand. a04 gets an
agent folder with an eval like a07 / a08. Ground truth for criteria never enters a04's
prompt (principle 3).

**Alternatives Considered:**
- Keep ADR 0017 (a03 mode only): rejected if M11 keeps "a04 validates"; coverage is not
  acceptance.
- a06 judges criteria directly: rejected. a06 scores one response against one scenario;
  a criterion spans several.
- An agent loop for a04: rejected (ADR 0017 principle; one call suffices).
