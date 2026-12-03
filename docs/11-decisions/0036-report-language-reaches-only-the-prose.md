# ADR 0036 — The report language reaches only a08's prose; selection is code and language-blind

**Status:** Accepted (owner, 2026-12-03: the invariance is structural; n = 10 measures the prose)
**Date:** 2026-12-03
**Context:** M6-T5 adds a08's impact report (Dev, QA, Business) with a language
parameter (`--lang tr`): business and QA readers in Turkey read Turkish. ROADMAP
asks that the language change no selection and no catch rate, and calls for a
decision with n ≥ 10. A model that writes in another language can also decide
differently in it. If the report's model call also chose what to re-run, the
language would become an input to the selection.

**Decision:**
- **Code decides, then the model writes.** a08 reads a finished change flow (impact,
  route, replay, delta). Code reduces it to `facts`: the scenarios to update, re-run,
  ask about and add, the misses, the route, the replay's alarm and counts, the
  changed elements. Code lays out the three reports from them (ADR 0017).
- **The language reaches two places only:** the labels (tables in code, English and
  Turkish; any other code gets English labels around its prose) and a08's one model
  call (`impact_summary`: business summary, QA note, one plain sentence per changed
  element). Nothing a08 writes is read by impact, routing, replay or scoring.
- **The model's prose is checked by code:** each changed element exactly once, and
  no number missing from the document and the facts (`10 000` = `10.000` =
  `10,000`). A failed check goes back as a correction.
- `--lang` is a code (`en`, `tr`, `pt-BR`), not a name. `--no-model` writes the
  prose by code (counts, before → after).
- `impact-report.json` keeps `facts` apart from `prose`, so the claim is checkable.

**The n ≥ 10 condition.** Selection and catch rate do not depend on the language by
construction: they exist before a08 runs and it never writes them. A test builds the
report in `en`, `tr` and `de`, with and without the model, and compares the facts.
They are equal, every time. Ten runs of a deterministic comparison would measure
nothing. What can vary is the prose: is it in the asked language, faithful, and
unmoved by an injected document? a08's eval set measures that with the judge, n = 10
(`eval_runner.py agents/a08_reporting/eval_dataset.jsonl --runs 10`). It is paid,
and waits for a session with the API key.

**Consequences:** a Turkish report and an English one list the same tests. The
reasons and quotes inside the lists stay in the language they were recorded in, the
document's. Prose in a language without labels reads as mixed. A number the model
might rightly derive (a sum, a percentage of a count) is refused.

**Alternatives Considered:**
- Translate the whole report, lists and reasons included, with the model: rejected.
  It puts a model between the reader and the ids, and costs a call per report.
- Run the impact mapper in the report language: rejected. It would make the
  selection a function of the language, the thing the roadmap forbids.
- Measure the invariance with n = 10 paid chains per language: rejected. The facts
  are not written by the stochastic step, so the runs would differ only by the
  draw upstream.
