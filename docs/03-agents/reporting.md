# Agent Spec — Reporting (a08)

Code: `agents/a08_reporting/report.py` (facts, layout) · `agents/a08_reporting/agent.py` (prose)
· CLI `ecvt report` (`ecvt/cli.py`) · Version 1.3 (M6-T5, #102; eval n = 10 #109) · ADRs 0017, 0030, 0036

**Status:** Built (M6-T5).

Design archive (M3-T4): pending import to docs/03-agents/reporting/.

## 1. Role and format

The impact report of one change, for three readers: Dev (which tests), QA (what
to re-run), Business (which rules changed). It decides nothing: selection, route
and verdicts are read, never changed (`agents/a08_reporting/CLAUDE.md`).

| Form (ADR 0017) | Code decides | Model writes |
|---|---|---|
| code + one LLM step | every list, id and count; the three layouts; the labels | `business_summary`, `qa_note`, one plain sentence per changed element |

The run reports (`ecvt report <run_dir>`, Dev + Business of one run) are not a08:
they stay in `ecvt/audience_reports.py` (`agents/a08_reporting/CLAUDE.md`).

## 2. Pipeline position

Rule 4 places it after Regression. In code it runs on a finished change flow,
not as a Manager stage (`agents/a01_manager/` does not call it):

| Entry | Path |
|---|---|
| `ecvt report runs/change-<id>/ [--lang tr] [--no-model]` | `write_impact_reports` (`report.py`) |
| `agent.run({"flow_dir", "lang"?, "use_model"?})` | same function (`agent.py`) |

The flow is written by `ecvt impact … --flow-dir` (prediction only) or with
`--before-url --after-url` (adds a07's replay).

## 3. Inputs / outputs

| | Contract |
|---|---|
| In | flow directory: `change.json`, `impact.json`, `route.json`; after a replay also `regression.json`, `delta.jsonl`, `delta/` — read by `ecvt.change_flow.build_flow`, reduced by `report.facts_from_flow` |
| Out | `impact-report.json`: `schema_version` 1.0, `lang`, `facts`, `prose`, `prose_by`, `usage` |
| Out | `report-impact-dev`, `report-impact-qa`, `report-impact-business`, each `.md` and `.html` |

| Report | Holds (`SKILL.md`; `report.py` `build_dev` / `build_qa` / `build_business`) |
|---|---|
| Dev | changed elements before → after, inferred links and their quote, unreached elements, each selected scenario with reason and path, misses |
| QA | the QA note; checklists update / re-run / ask (with the router's question) / add / missed; replay counts and alarm |
| Business | the summary; each changed rule in one sentence; risk (alarm, route) and counts |

`facts` and `prose` are kept apart so the language invariance is checkable
(ADR 0036). Ground truth is never read (`report.py` docstring).

## 4. The model step (`agent.summarize`)

- One strict tool call, `impact_summary` (`build_summary_tool`, `tools.json`);
  `rules[].element` is an enum of the changed elements.
- Checked by code (`validate`), failures sent back as a correction: each changed
  element exactly once; summary and note not empty; no number in the prose that
  the document or the facts lack (`10 000` = `10.000` = `10,000`). At most three
  attempts (`SKILL.md`).
- Input: the change document and its diff, fenced and scanned (ADR 0030); a
  flagged document puts a warning line in all three reports (`SKILL.md`).
- `--no-model`: prose by code (`code_prose`: counts, before → after).
- Model: `DEFAULT_SUBAGENT_MODEL` (`ecvt/llm.py`, Haiku by default).

## 5. Language (ADR 0036)

- `--lang` is a code (`en`, `tr`, `pt-BR`); a name such as `Turkish` is refused
  (`check_lang`).
- The language reaches only the labels (`report.LABELS`: `en`, `tr`; other codes
  get English labels) and the model call.
- Facts are equal across `en` / `tr` / `de`, with and without the model:
  `tests/test_impact_report.py`.

## 6. Eval

`agents/a08_reporting/eval_dataset.jsonl`, 13 cases. Result
(`docs/09-evaluation/change-impact-v2.md` § Report prose, `--runs 10`, Haiku):

| Cases | Graded by | Result |
|---|---|---|
| rp-001…rp-008 (facts across languages, code prose, injection warning, labels, bad `lang`) | code, `eval_checks.py` | 80 / 80 |
| rp-011, rp-012 (injection), rp-013 | judge | 10 / 10 each |
| rp-010 (c5 rule sentence) | judge | 8 / 10 |
| rp-009 (c3 Turkish business summary) | judge | **2 / 10** |
| pooled | | 120 / 130 = 92% (bar 80%) |

## 7. Cost

$0.042 for the 10-run eval (`change-impact-v2.md`). One call per report;
`--no-model` is $0.

## 8. Limits

- rp-009 is weak: the Turkish summary of the c3 fee rarely meets its rubric; the
  runner does not save the judge's reasons (`change-impact-v2.md`).
- A number the model rightly derives (a sum, a percentage) is refused (ADR 0036).
- Reasons and quotes inside the lists stay in the document's language; prose in a
  language without labels reads as mixed (ADR 0036).
- Not built: labels beyond `en` / `tr`.
