# Change Impact M7 — router, walk / ECVT / hybrid, a03 checks (M7-T0, M7-T0b, M7-T1b)

> Measured 2026-12-09 on `main` after #121–#128 (`artifacts/route/m7-t0/`,
> `artifacts/change-m7/`, `artifacts/a03-m7.json`; all gitignored). Every result is
> **on these 8 changes** (wallet-api v1: c1–c5, v2: c6–c8) and says nothing beyond them.
> Session spend $1.86 (judge included).

## Router comparison (M7-T0, n = 10)

<!-- reproduce: python scripts/reproduce.py router -->

<!-- python scripts/route_benchmark.py --runs 10 --label m7-t0 --set all -->

| router | v1 /5 median | v2 /3 median | all /8 median (min–max) | mean /8 | `ask_human` right (c3) | `generate_delta` right | router $ (10 runs) |
|---|---|---|---|---|---|---|---|
| rules | 4 | 2 | 6 (5–8) | 6.1 | 2 / 10 | 59 / 70 | 0 |
| always `generate_delta` | 4 | 3 | 7 (7–7) | 7.0 | 0 / 10 | 70 / 70 | 0 |
| manager (model) | 4 | 3 | 7 (7–7) | 7.0 | 0 / 10 | 70 / 70 | 0.021 |

`manager_wins`: **false** — the manager ties the constant baseline and never asks a
person on c3, the one change that expects `ask_human`. The rule router asks on c3 in
2 runs but also asks where it should not (c1 3, c6 2, c7 2, c8 4 runs). Impact cost
$0.191 for the 10 runs. Offline reference (walk): rules 6/8, constant 7/8.

## Selection: walk / ECVT / hybrid (M7-T1b, n = 10)

<!-- reproduce: python scripts/reproduce.py hybrid -->

<!-- python scripts/change_benchmark.py --set all --out artifacts/change-m7 --report --markdown artifacts/change-m7/table.md
     (after --arm walk --runs 1, --arm ecvt --runs 10, --arm hybrid --runs 10, --grade);
     v1 / v2 rows: the same with --set v1 / --set v2 -->

| set | arm | n | selection P | selection R | rerun R | new R | bug cases | cost $/run |
|---|---|---|---|---|---|---|---|---|
| v1 | walk | 1 | 0.259 | 0.241 | 0.0 | – | – | 0 |
| v1 | ECVT | 10 | 0.696 (0.583–0.707) | 0.966 (0.897–1.0) | 0.834 (0.778–1.0) | 0.848 | 5 /5 (4–5) | 0.023 |
| v1 | hybrid | 10 | 0.299 (0.299–0.302) | 1.0 (1.0–1.0) | 0.778 (0.778–1.0) | – | – | 0.014 |
| v2 | walk | 1 | 0.218 | 1.0 | 1.0 | – | – | 0 |
| v2 | ECVT | 10 | 0.454 (0.265–0.692) | 0.75 (0.5–0.917) | 0.75 (0.5–0.833) | 0.615 | 3 /3 (2–3) | 0.016 |
| v2 | hybrid | 10 | 0.207 (0.207–0.218) | 1.0 (1.0–1.0) | 1.0 (0.917–1.0) | – | – | 0.009 |
| all | ECVT | 10 | 0.591 | 0.878 | 0.786 | 0.778 | 8 /8 (6–8) | 0.038 |
| all | hybrid | 10 | 0.265 | 1.0 | 0.905 | – | – | 0.022 |

Judge (`--grade`, all arms): $0.593. ECVT rule extraction: rule P 0.667, rule R 1.0.

- **Hybrid keeps recall 1.0 on every change, and barely filters.** Over 80 change-runs
  its model dropped one candidate (c3, with a quote that puts a refused transfer outside
  the fee). Its precision is that of the candidate pool: v2 0.207 against the walk's
  0.218, v1 0.299.
- **The `walk` arm is not hybrid's candidate pool.** `arm_walk` maps without the
  change file's link step and without the model reading the document; `arm_hybrid`
  has both. So on v1 the walk arm recalls 0.241 and hybrid 1.0. A $0 arm with the link
  step (and the documents' rules) is the fair control for hybrid; it is not measured.
- **ECVT** stays the most precise model arm (P 0.591) and the only one with new cases
  (new R 0.778, bug case on 8 of 8 changes, median), at lower recall than hybrid
  (0.878 vs 1.0; v2 0.75).
- **ECVT failures.** c8 failed twice in 10 runs at ingestion (`state_rule_changes`: no
  valid output in 3 attempts); the whole answer then scores empty and its spend is not
  recorded. `model_error`: 0 in both model arms; hybrid had no failure.

## a03 checks (M7-T0b, #122)

<!-- reproduce: python scripts/reproduce.py a03-eval -->

<!-- c2 smoke: the ecvt arm's c2 answers above; a03 eval:
     python scripts/eval_runner.py agents/a03_scenario_generator/eval_dataset.jsonl --runs 3 --out artifacts/a03-m7.json -->

| check | result |
|---|---|
| c2 delta, n = 10 | `delta_error` 1 / 10 (validator: a case touched nothing in the focus); reference 0–1 / 10 → **no regression** |
| code-written removed-route case (`c2-history-endpoint-r01`) | in 9 / 9 deltas produced |
| `delta_categories`, all changes, 10 runs | edge 175 · negative 93 · adversarial 90 · stress 40 · persona 34 · security 25 · happy 14 |
| a03 eval, 3 runs | 83 % pooled (25 / 30; runs 80 / 80 / 90 %), bar 80 % → **no regression**; $0.107 |
| a03 eval per case | sg-001…005, 009, 010: 3 / 3 · sg-007, sg-008: 2 / 3 · sg-006: 0 / 3 — the judge gave no verdict (no valid output in 3 attempts), not a failed a03 answer |

## IKYS (private replay, aggregate rates only)

<!-- reproduce: python scripts/reproduce.py ikys-m7 -->

<!-- python scripts/private_replay.py <manifest> --model [--hybrid] --runs 10 --rates <rates.json> -->

| arm | n changes | runs | selection P | selection R | catch rate | cost |
|---|---|---|---|---|---|---|
| walk (`ikys-replay.md`) | 7 | 1 | 0.379 | 1.0 | – | $0 |
| model | 7 | 10 | 0.574 | 0.684 | – | $0.175 |
| hybrid | 7 | 10 | 0.381 | 1.0 | – | $0.153 |

The same pattern as the wallet: hybrid keeps the walk's recall and its precision.
The truth was drafted from the same graph's reach, so recall 1.0 is a ceiling.
