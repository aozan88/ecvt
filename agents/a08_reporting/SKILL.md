---
name: reporting
description: The impact report of one change — Dev (which tests), QA (what to re-run), Business (which rules changed) — laid out by code, with one model call for the prose in the report's language.
---

# Reporting Agent (a08, v1.3, M6-T5)

## Role
Turn one change flow into three reports. Code decides and lays out everything a
reader acts on; one model call writes the prose (ADR 0017). The report language
(`--lang`) reaches only that call and the labels (ADR 0036).

## Inputs
A change flow directory (`ecvt impact … --flow-dir runs/change-<id>/`, with or
without the replay URLs): `change.json`, `impact.json`, `route.json`, and when
replayed `regression.json`, `delta.jsonl`, `delta/`. `ecvt.change_flow.build_flow`
reads it; `report.facts_from_flow` reduces it to the facts.

## Outputs
Into the flow directory:
- `impact-report.json` — `facts` (code: selection lists, counts, route, replay,
  elements), `prose` (model or code), `lang`, `prose_by`, `usage`.
- `report-impact-dev`, `-qa`, `-business` — `.md` and `.html`.

| Report | For | Holds |
|---|---|---|
| Dev | developers | changed elements before → after, inferred links and their quote, unreached elements, each selected scenario with reason and element, misses |
| QA | testers | the QA note; checklists: update, re-run, ask (with the router's question), add, missed; the replay's counts and alarm |
| Business | product, business | the summary; each changed rule in one plain sentence; risk (alarm, route) and counts |

## The model step
`agent.summarize(facts, document=…, lang=…)` → `impact_summary`:
`business_summary`, `qa_note`, `rules[{element, plain}]`. Checked by code:
- every changed element exactly once;
- every number in the prose appears in the document or the facts (`10 000`,
  `10.000` and `10,000` count as one);
- a failed check goes back as a correction (at most three attempts).
The document is fenced and scanned (ADR 0030); a flagged document gets a warning
line in all three reports.

Without the model (`--no-model`): the prose is code — counts and before → after.

## Language
`--lang en | tr | <code>`. English and Turkish labels are in `report.LABELS`;
another language gets English labels around prose in that language. The facts do
not depend on the language or on the model: `tests/test_impact_report.py` checks it.

## Eval
`eval_dataset.jsonl`: free cases graded by code (`eval_checks.py`: facts across
languages, code prose, warnings, labels) and model cases graded by the judge
(language, faithfulness, an injected document). Run the model cases ten times
(`eval_runner.py --runs 10`) for the language decision (ROADMAP M6-T5, ADR 0036).
