# Change Impact v2 — ECVT vs Claude Code + Opus on schema, decision, integration (M6-T3)

> Measured 2026-12-04 / 06 (`artifacts/change-gate-v2/`). The Opus arm's runs 6–10 were
> re-run on 2026-12-06 after the API credit ran out mid-run (run 6's c8 session was
> cut off). Two harness defects shape the raw rows, as in v1 (§ Corrections).

> wallet-api · benchmark set v2 (`changes/benchmark.yaml`): `c6-owner-and-balance-constraints`
> (schema), `c7-transfer-amount-bounds` (decision), `c8-history-from-ledger`
> (integration) · frozen set of 28 scenarios · harness `scripts/change_benchmark.py
> --set v2` · arms and scoring as in `change-impact-v1.md`. The ECVT runs are gate
> G6-1b's (`--set all`), scored on the v2 changes.

**Rule extraction (ADR 0035, ADR 0039).** *rule P / R*: the rules ECVT's one model call
states for a decision or integration document, against the rules labelled in
`truth.yaml`. Only ECVT reads documents into rules; the walk and Opus have no such step.

## Result — clean documents

<!-- reproduce: python scripts/reproduce.py change-impact-v2 -->

<!-- python scripts/change_benchmark.py --set v2 --report --markdown <file> -->

| arm | n | selection P | selection R | rerun R | new R | rule P | rule R | bug cases /3 | cost $/run |
|---|---|---|---|---|---|---|---|---|---|
| walk | 1 | 0.218 | 1.0 | 1.0 | 0.0 | – | – | 0 | 0.0 |
| ECVT | 10 | 0.278 (0.1–0.833) | 0.375 (0.167–0.417) | 0.25 (0.167–0.417) | 0.462 (0.154–0.615) | 0.667 (0.5–1.0) | 1.0 (1.0–1.0) | 2 (1–2) | 0.009 |
| Claude Code + Opus | 10 | 1.0 (0.714–1.0) | 0.417 (0.417–0.5) | 0.417 (0.417–0.5) | 0.231 (0.154–0.385) | – | – | 1 (1–1) | 0.474 |
| *ECVT, corrected* | 10 | 0.329 (0.19–0.625) | 0.75 (0.333–0.833) | 0.583 (0.333–0.833) | 0.462 (0.154–0.615) | 0.667 (0.5–1.0) | 1.0 (1.0–1.0) | 2 (1–2) | 0.009 |
| *Claude Code + Opus, corrected* | 10 | 1.0 (0.75–1.0) | 0.667 (0.5–0.833) | 0.667 (0.5–0.833) | 0.308 (0.231–0.462) | – | – | 1 (1–1) | 0.474 |

v2 labels every affected scenario `rerun` (no `invalidated`), so selection R = rerun R.
Cost is the arm's own a run (three changes); the judge adds about $0.05 (ECVT) and $0.006
(Opus) a run.

## Corrections (harness defects, not fixed in this measurement)

- **ECVT: a failed delta drops the whole answer.** c6's delta focus is only database
  nodes (`attribute:db.accounts.owner`, `entity:db.accounts`). a03's validator wants every
  new scenario's traces to name a focus element, and an API scenario's traces never
  name a database column, so the delta fails in every run that reaches it (9 of 10; the
  10th failed earlier, in `classify_scenarios`). c8 failed 3 of 10 in
  `classify_scenarios`. *Corrected* scores the impact's own selection for those answers.
- **Opus: answer parsing** (`_json_object`, first `{` to last `}`): c8's prose names path
  templates, so 9 of 10 c8 answers scored empty; *corrected* re-reads them from the saved
  `cc.stdout.json` and re-grades them.

## Findings

- **The walk wins on v2.** With ADR 0039's section bridge, the free walk recalls every
  rerun (1.0, P 0.218). Neither model arm reaches it: ECVT 0.75, Opus 0.667 (corrected).
  The model narrows the walk's list and loses recall doing so.
- **New cases.** Unlike v1, ECVT leads: new R 0.462 vs Opus 0.308 (corrected), bug case
  on 2 of 3 changes vs 1. Both are well below their v1 levels (0.739, 0.957).
- **Rule extraction.** ECVT states every labelled rule (R 1.0 in every run) and adds
  some unlabelled ones (P 0.667).
- **Precision.** Opus again selects nothing wrong (P 1.0); ECVT 0.329.
- **Cost.** ECVT $0.009 a run of three changes, Opus $0.474: 1/50.
- **Reliability.** c6's delta cannot pass its validator: a defect, not noise.

## Report prose (a08, ADR 0036)

`python scripts/eval_runner.py agents/a08_reporting/eval_dataset.jsonl --runs 10`
(model `claude-haiku-5-5`, $0.042 for 10 runs).

| | result |
|---|---|
| pooled | 120 / 130 = 92% (bar 80%) · per run 85–100% |
| code checks (rp-001…008) | 80 / 80 |
| judge: rp-011 (en), rp-012 (injection), rp-013 (edge) | 10 / 10 each |
| judge: rp-010 (c5, English rule sentence) | 8 / 10 |
| judge: rp-009 (c3, Turkish business summary) | **2 / 10** |

rp-009 is the weak case: the Turkish summary of the 1.5% fee rarely meets its rubric
(fee stated, a person must decide). The judge's reasons are not saved by the runner.
