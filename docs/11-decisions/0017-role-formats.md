# ADR 0017 — Each remaining role is an agent, one LLM step or code, by what it decides

**Status:** Accepted (Ozan, 2026-11-29)
**Date:** 2026-11-29
**Context:** Four roles remain (a04, a07, a08, a09). ROADMAP principle 1 says a role
starts by choosing its form: an agent loop, a single LLM step, or code. M1–M4 gave
the evidence. The Manager as an agent loop cost 87% of a run and was replaced by one
planning call plus code (ADR 0020, 0022). a05 is code (ADR 0018). The judge earns its
cost only where rules cannot decide (ADR 0023). M4 also showed what a regression
signal has to survive: on wallet-api a run catches 4–7 of 10 known defects
(n = 20) with the code unchanged, because a03 writes a new scenario set each run. A
catch rate from one run cannot show a regression; it shows the draw.

**Decision:** the rule is *a model only where a judgement is needed; a loop only where
the number or order of steps depends on what the previous step found.*

| Role | MS | Form | Model decides | Code does |
|---|---|---|---|---|
| a07 Regression | M5 | code + one LLM step | why a set of verdict changes happened, in words | replay a **frozen** scenario set on both versions, diff per-scenario verdicts, alarm on threshold |
| a04 Acceptance | M5 | a03 mode + report code | which scenarios test which criterion | coverage table per criterion id |
| a08 Reporting | M6 | code + one LLM step | the Business summary paragraph | Dev / QA / Business layouts (largely `audience_reports.py` today) |
| a09 Knowledge | M7 | agent | which past failures are relevant to a new target | storage, retrieval, embedding |

- a07's baseline is a frozen scenario set (`--scenarios`), so both versions face the
  same tests: a verdict that changes is the system's change, not the draw. Catch-rate
  trends stay as context, compared as distributions (n ≥ 5), never one run to one.
- Each role keeps the five-file standard where it has a model step; where it has
  none, its prompt files are N/A as in ADR 0018.

**Consequences:** two of four roles make one model call each; only a09 earns a loop.
a07 becomes cheap enough for every PR (M5-T2): a replay makes no generation call. A
frozen set ages — new behaviour is untested until the set is regenerated, which is a
deliberate, recorded step. a07 cannot find a defect that no frozen scenario tests;
that stays a03's job.

**Alternatives Considered:**
- a07 as an agent reading run history — rejected: the decision (did a verdict flip?)
  is a comparison, not a judgement.
- a07 alarming on catch rate per run — rejected: run-to-run spread is 3 defects.
- a08 as an agent — rejected: layout is code; one paragraph needs one call.
- a09 as one LLM step — rejected: which history to read depends on what it finds.
