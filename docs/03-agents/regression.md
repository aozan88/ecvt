# Agent Spec — Regression (a07)

Code: `agents/a07_regression/agent.py` · CLI `ecvt/cli.py` (`ecvt regression`, `ecvt impact … --before-url --after-url`)
· Version 1.2 (M5-T6, #89; eval #94) · ADRs 0017, 0018, 0026, 0030

**Status:** Built (M5-T6). No new work in Etap 3 (ADR 0044 Rejected; `ROADMAP.md` § Etap 3 dışında).

## 1. Role and format

Says what a change did to the existing tests, by observation: the same **frozen**
scenario set is replayed on the system before and after the change, so a verdict
that flips is the system's change, not a03's draw (ADR 0017).

| Form (ADR 0017) | Code decides | Model decides (opt-in) |
|---|---|---|
| code + one LLM step | per-scenario class, alarm, prediction × observation table | why each changed scenario changed, in words (`explain`) |

The model never re-decides a verdict or the alarm (`agent.py` docstring,
`system_prompt.md` constraints).

## 2. Pipeline position

Rule 4 places it after Evaluation: it reads two finished replays (execute +
evaluate). It is **not** a Manager stage: `agents/a01_manager/` does not call it.
Entry points:

| Entry | Path |
|---|---|
| `ecvt regression --before <run> --after <run> [--impact] [--explain --change] [--fail-on-alarm]` | `diff_runs` → `explain` (`ecvt/cli.py` `write_regression`) |
| `ecvt impact --change … --scenarios … --before-url … --after-url …` | change → impact → route → replay both → `diff_runs` (`ecvt/cli.py` `_change_flow`) |
| PR workflow (`impact-on-pr.yml` → `action.yml` → `ecvt pr`) | base vs. head replay of the selected scenarios → `diff_runs`, writes `regression.json` |

Replays run a05 as code (ADR 0018). a09 learns from the `regression.json` this
agent writes (ADR 0041).

## 3. Inputs / outputs

| | Contract |
|---|---|
| In | two run directories of one scenario set: `scores.jsonl`, `executions.jsonl`, `scenarios.jsonl` (`load_run`, `diff_runs`) |
| In, optional | `impact.json` (each scenario's predicted `label`); the change document (for `--explain`) |
| Out | `regression.json` = `RegressionReport`: `schema_version` 1.0, `change`, `before_run`, `after_run`, `alarm`, `counts`, `agreement`, `summary`, `model`, `usage`, `scenarios[]` |
| Per scenario | `ScenarioDiff`: `id`, `title`, `change`, `before` / `after` `Observation` (`verdict`, `action_statuses`, `probes[{name, status, body}]`), `predicted`, `racy`, `why` |

**Classes** (`_classify`): `newly_failing` (pass → fail), `newly_passing`
(fail → pass), `verdict_changed`, `observation_changed` (same verdict, different
statuses or probe bodies), `unchanged`, `only_before`, `only_after`.

- Probe bodies are neutralised: run-bound ids are replaced by their binding name
  (`_neutral`), so two runs compare.
- `alarm` is true when any scenario is `newly_failing`.
- `agreement`: predicted label → `{changed, unchanged}`; `only_*` scenarios are left out.
- `racy`: `concurrency > 1` in the scenario set.

## 4. The model step (`explain`)

- One strict tool call, `regression_explanation` (`build_explain_tool`;
  shape in `tools.json`): `summary` + one `why` per changed scenario; the `id`
  enum is the changed scenarios, and the validator requires each exactly once.
- No changed scenario → no call; the summary is written by code.
- Input: the change document and the observations, both fenced (ADR 0030,
  `ecvt/untrusted.py`); the prompt treats them as data (`system_prompt.md`).
- Model: `DEFAULT_SUBAGENT_MODEL` (`ecvt/llm.py`, Haiku unless
  `ECVT_SUBAGENT_MODEL`); `max_tokens` 8192.

## 5. Eval

`agents/a07_regression/eval_dataset.jsonl`, 14 cases (CHANGELOG 1.2.0 "a07 eval set"):

| Cases | Graded by | Result |
|---|---|---|
| rg-001…rg-011 (classes, alarm, agreement, racy, mixed set, no call when nothing changed) | code, `eval_checks.py` `matches_expected` | 11/11, $0 (CHANGELOG; `docs/10-roadmap/etap2.md` M5-T6) |
| rg-012…rg-014 (announced fee, unannounced 500, injected instructions) | LLM judge on `explain` | no published result found |

Bar: ≥ 80% (root `CLAUDE.md`). Unit tests: `tests/test_regression.py`.

## 6. Cost

- The diff: $0, no model call (ADR 0017: cheap enough for every PR).
- `--explain`: one call per report; no published per-call cost.
- The replays themselves cost no model call (a05 is code, ADR 0018); scoring
  them may call the a06 judge (ADR 0023).

## 7. Limits

- A frozen set ages: new behaviour is untested until the set is regenerated
  (ADR 0017). a07 cannot find a defect no frozen scenario tests; that stays a03's.
- Needs both versions runnable. IKYS's scenarios are not run (ADR 0038), so
  IKYS has no a07 replay (ADR 0044 context).
- A racy scenario can differ between two runs of one version; it is flagged, not
  excluded.
- Smoke result (`docs/10-roadmap/etap2.md` M5-T6): on c2 prediction = observation (5/5 changed,
  23/23 unchanged); on c3 the walk-only impact predicted nothing while the replay
  saw 18 scenarios change.
- Not built: alarm thresholds beyond "anything newly fails"; catch-rate trends
  stay context, never a07's signal (ADR 0017).
