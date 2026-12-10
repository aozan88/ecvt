# Hybrid selection — walk, candidates, hybrid, ECVT (M7-T1b)

> Measured 2026-12-09 on `main` after #139 (`artifacts/change-m7c/`, gitignored).
> Wallet-api only. Every result is **on these 8 changes** (v1: c1–c5, v2: c6–c8) and
> says nothing beyond them. The IKYS section is M7-D (2026-12-10, after #139), **on
> those 7 changes**.

<!-- reproduce: python scripts/reproduce.py hybrid -->

## Question

Which scenarios must run again after a change? Hybrid lets the graph name the
candidates at $0. It then lets a model drop the candidates it can show the change
leaves alone. Does that beat the graph alone (walk, candidates), and does it beat ECVT,
where the model labels every scenario?

## Method

- **walk**: the graph alone, no model ($0, one run).
- **candidates**: hybrid's pool before the model. It is derived from the hybrid run at
  `--report`.
- **hybrid** (`map_impact(selection="hybrid")`, mode `rules+filter`): a candidate stays
  `rerun` unless the model quotes the words that put it outside the change.
- **ECVT**: the full model arm. It is routed by `rules` (ADR 0043) and adds new cases.
- Precision and recall come from code against each change's `truth.yaml`, with no judge.
  n = 10 runs per model arm. Each cell is the median, with min–max in brackets.
- M7-C re-ran only hybrid. walk and ECVT were copied from `artifacts/change-m7b/`.
  Those ECVT runs predate #139: they were routed with `rules+check`, and in runs 4 and 6
  c7 failed at ingestion.

<!-- python scripts/change_benchmark.py --set all --out artifacts/change-m7c --arm hybrid --runs 10
     python scripts/change_benchmark.py --set {all,v1,v2} --out artifacts/change-m7c --report -->

## Results (M7-C, n = 10)

| set | arm | selection P | selection R | rerun R | new R | cost $/run |
|---|---|---|---|---|---|---|
| v1 | walk | 0.259 | 0.241 | 0.0 | – | 0 |
| v1 | candidates | 0.299 | 1.0 | 1.0 | – | (hybrid's) |
| v1 | hybrid | 0.547 (0.483–0.592) | 1.0 (0.966–1.0) | 1.0 (0.778–1.0) | – | 0.011 |
| v1 | ECVT | 0.687 (0.562–0.718) | 0.966 (0.897–1.0) | 0.834 | 0.848 | 0.028 |
| v2 | walk | 0.218 | 1.0 | 1.0 | – | 0 |
| v2 | candidates | 0.207 (0.207–0.218) | 1.0 | 1.0 | – | (hybrid's) |
| v2 | hybrid | 0.257 (0.179–0.333) | 0.833 (0.75–0.833) | 0.833 | – | 0.007 |
| v2 | ECVT | 0.487 (0.308–0.75) | 0.75 (0.5–0.833) | 0.75 | 0.615 | 0.018 |
| all | walk | 0.232 | 0.463 | 0.571 | – | 0 |
| all | candidates | 0.265 (0.265–0.27) | 1.0 | 1.0 | – | (hybrid's) |
| all | hybrid | 0.401 (0.345–0.459) | 0.951 (0.902–0.951) | 0.905 | – | 0.018 |
| all | ECVT | 0.600 (0.5–0.673) | 0.890 (0.829–0.951) | 0.762 | 0.75 | 0.047 |

- **Drops.** Over 80 change-runs the model decided 1517 candidates and dropped 606
  (40 %). 25 of the drops were labelled scenarios: c8 20, c3 3, c1 1, c6 1.
- **Recall against candidates.** The pool recalls 1.0. Hybrid recalls 0.951; every
  scenario it loses is one of the 25 wrong drops.
- **Hybrid against ECVT.** Neither wins on both scores:
  - Hybrid recalls more (0.951 against 0.890) for about 40 % of ECVT's cost.
  - ECVT is more precise (0.600 against 0.401).
  - ECVT is the only arm that writes new cases (new R 0.75, bug case on 8 / 8).
- **c8's 20 wrong drops** are two scenarios in every run (fz-02, fz-16). The model
  quoted "is answered from the wallet's own records" and argued that the scenario
  asserts no content of the transaction list. The truth says the scenario probes that
  list. This is a judgement the prompt did not change; the code was not fitted to it.
- `model_error`: 0, and no change failed in the hybrid arm. Hybrid spent $0.185 for the
  10 runs.

## Prompt history (`FILTER_SYSTEM`)

| stage | drops / 80 change-runs | labelled scenarios dropped | all P / R |
|---|---|---|---|
| M7-T0 (#121–#128) | 1 | 0 | 0.265 / 1.0 |
| M7-B (#135, tighter filter) | 1135 | 89 (c3 53, c8 25, c6 5, c1 4, c4 2) | 0.808 / 0.768 |
| M7-C (#139, keep a refused request; quotes without diff marks) | 606 | 25 (c8 20, c3 3, c1 1, c6 1) | 0.401 / 0.951 |

#139 is the prompt change. It says three things:
- a scenario that expects a refusal still sends the request the rule applies to;
- a sentence that only announces the change puts nothing outside it;
- with no quote, the candidate stays `rerun`.

c3's wrong drops fell from 53 to 3.

## Limits

- Eight changes of one small API, and seven IKYS changes. The truth was written by the
  same project that built the graph (IKYS: drafted from its reach), so candidates' and
  the walk's recall of 1.0 is a ceiling, not a finding.
- The ECVT rows are M7-B runs (routed with `rules+check`; c7 empty in 2 runs). M7-C
  did not re-run them.
- The hybrid prompt was tuned twice against these same 8 changes. The M7-C numbers are
  therefore in-sample.

## IKYS

<!-- reproduce: python scripts/reproduce.py ikys-m7 -->

M7-D, 2026-12-10, `main` after #139. Seven real changes of a private system, aggregate
rates only: no change, scenario or commit leaves its machine. Precision and recall are
pooled over the runs. The last column is the per-run median (min–max).

| arm | n changes | runs | selection P | selection R | cost | per run P / R |
|---|---|---|---|---|---|---|
| walk | 7 | 1 | 0.379 | 1.0 | $0 | – |
| hybrid | 7 | 10 | 0.464 | 0.784 | $0.202 | 0.467 (0.404–0.517) / 0.840 (0.6–0.92) |
| model | 7 | 10 | 0.550 | 0.724 | $0.188 | 0.557 (0.459–0.633) / 0.740 (0.6–0.84) |

- **Upper bound.** IKYS's truth was drafted from the same graph's reach as the walk.
  Walk recall 1.0 holds by construction, so every recall here is bounded by it.
  A high hybrid recall would be a ceiling, not a finding.
- **Against earlier IKYS runs:**

  | stage | hybrid P / R | model P / R |
  |---|---|---|
  | M7-T0 (before #135) | 0.381 / 1.0 | 0.574 / 0.684 |
  | M7-B short run (after #135) | 0.516 / 0.712 | – |
  | M7-D (after #139) | 0.464 / 0.784 | 0.550 / 0.724 |

  #139 gave back part of the recall the tighter filter (#135) lost, at some precision.
  This is the wallet's pattern on a different system.
- **Drops.** Over 70 change-runs the model decided 634 candidates and dropped 238
  (38 %). 54 of the drops were labelled scenarios, 42 of them in two changes. The model
  arm left 318 walk-reached scenarios `untouched`, 66 of them labelled.
- **Hybrid against model.** Neither wins on both scores, as on the wallet. Hybrid
  recalls more (0.784 against 0.724), the model is more precise (0.550 against 0.464),
  at about the same cost.
- `model_error`: hybrid 2 of 70 change-runs, model 1 of 70. The model found no verbatim
  quote in 3 attempts, so the walk's answer stood (by design: recall first).

<!-- python scripts/private_replay.py <manifest> --model --hybrid --runs 10 --rates <rates-hybrid.json> --out <replay-hybrid>
     python scripts/private_replay.py <manifest> --model --runs 10 --rates <rates-model.json> --out <replay-model> -->
