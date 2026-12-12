# Agent Spec — Evaluation (a06)

Code: `agents/a06_evaluation/`, `ecvt/eval_server.py`, `ecvt/scoring.py` · Version 1.2 (M3-T3)
· 2026-11-25 · ADRs 0005, 0007, 0009, 0013, 0014

## 1. Role

Turns each execution record into a verdict — `pass`, `fail` (candidate
defect), `inconclusive`, `not_run` — with the reason. Rules first (free,
exact), the LLM judge only where rules cannot settle it. Evaluation is the only
place ECVT scores; plugins contribute rules, never scores (ADR 0013).

## 2. Pipeline position

Last stage: execution → **evaluation**. Entry points: the chain (`ecvt run`),
the Manager stage `run_evaluation`, and `python -m agents.a06_evaluation.agent
[--plugin <name>] [--no-judge]` for re-scoring a saved run.

## 3. Inputs / outputs

| | Contract |
|---|---|
| In | scenarios (for each `expectation`) + execution records, paired by id; the run plugin's `domain_rules` |
| Out | one `ScenarioScore` per scenario: verdict, `defect_suspected`, summary, a `rule` dimension (every check) and, when judged, a `judge` dimension |
| Artifact | `scores.jsonl` (chain) · `runs/<run_id>/evaluation.json` (Manager) |

`ground_truth.yaml` is not an input: catch rate is computed afterwards by
reporting (ADR 0007).

## 4. Rules — in the ecvt-eval MCP server

a06 does not run rules itself: for each scenario it calls `score_response`
on `ecvt-eval` (`python -m ecvt.eval_server`, stdio, one session per run) and
gets the rule dimension back. If the server cannot start or refuses an input,
scoring fails (`EvalServerError`); there is no in-process fallback.

Generic, true of any HTTP API (`ecvt/scoring.py`): execution outcome · status
in `expected_status` · no 5xx · repeats rejected or not (inconclusive when all
accepted) · probes readable (a 5xx or no answer fails; a 4xx is inconclusive,
since a probe may be checking that something is gone).

Domain rules come from the plugin (`Plugin.domain_rules()`), run on completed
executions beside the generic checks and fold the same way. A rule that raises
is recorded `inconclusive`. `rest_api` has none; `wallet` has 7:

| Rule | Fails when |
|---|---|
| `no_negative_balance` | a balance read after the action is < 0 |
| `transfer_amount_positive` | a transfer of 0 or less is accepted |
| `no_self_transfer` | a transfer to the same account is accepted |
| `amount_in_minor_units` | a sub-cent amount is accepted |
| `balance_in_minor_units` | a reported balance has more than 2 decimals |
| `replay_applied_once` | a replayed transfer (`repeat` ≥ 2) moves money more than once |
| `balances_reconcile` | the two accounts' total changes, or the source moved by no whole number of accepted transfers |

Each passes on a correct wallet, including one that answers a replay 2xx
without moving money twice.

## 5. Folding and the judge

Any `fail` → `fail`; else any `not_run` → `not_run`; else any `inconclusive`
→ `inconclusive`. The judge (Haiku, forced tool use, one verdict per
invariant) runs on `fail`, `inconclusive`, or `pass` with natural-language
invariants — no rule can check those, so a pass without the judge would claim an
invariant nobody read; at most 6 in parallel. `ECVT_JUDGE_ON=fail_or_inconclusive`
skips the pass case: 16% cheaper a run, same catch rate, but a06's eval falls to
87% (ADR 0023). The same folding applies across
dimensions: a judge `fail` makes the scenario `fail`; a judge `inconclusive`
over a rule `pass` makes it `inconclusive`, never `fail`.

## 6. Eval

`agents/a06_evaluation/eval_dataset.jsonl`, 21 cases: 5 rule, 5 judge, 5 hybrid
(100 %, M1-T6), 5 injection (M8-T6) and one negative rule case, ev-n01 (M8-T13): an
expectation that allows a 5xx must still fail the run. Two negative cases in all
(ev-j05, ev-n01). Wallet rules: `tests/test_scoring.py`.
