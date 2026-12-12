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

## M7-B (2026-12)

> Measured 2026-12-09 on `main` after #134–#137 (`artifacts/route/m7b-router-r*/`,
> `artifacts/change-m7b/`, `artifacts/a03-m7b.json`). Wallet only, **on these 8
> changes**. New since M7-T0: the router is `rules` with a capped open-case check
> (ADR 0043), the hybrid filter is tighter and `candidates` (the hybrid's pool before
> the model) is reported as its control (#135), failed changes record their spend (#136).
> Session spend about $1.85 (judge $0.66).

### c8 ingestion (`ecvt change examples/wallet-api/changes/c8-history-from-ledger` × 5)

5 / 5 succeeded ($0.004); the rules found vary (added 1–2, changed 2–3). In the
benchmark arms below, ingestion (`state_rule_changes`) still failed 4 times in 40
change-runs of c7 / c8 (two arms × 10 runs), always on a quote: a removed line quoted with its `-` marker
and cut short (c7, 3 times), or two `+` lines quoted as one (c8, once).

### Router (ADR 0043, n = 10)

<!-- reproduce: python scripts/reproduce.py router -->

| router | v1 /5 median | v2 /3 median | all /8 median (mean) | `ask_human` right (c3) | `generate_delta` right | $ (10 runs) |
|---|---|---|---|---|---|---|
| rules | 4 | 2 | 6 (6.0) | 2 / 10 | 58 / 70 | 0 |
| rules + check | 3 | 2 | 6 (5.5) | **10 / 10** | 45 / 70 | 0.103 |
| always `generate_delta` | 4 | 3 | 7 (7.0) | 0 / 10 | 70 / 70 | 0 |

`check_wins`: **false**. The check finds c3 every time, but asks where it should not
more often than the rules alone: c2 10, c1 6, c6 4, c7 3, c8 3 runs. Of 80 routes it
asked in 72, failed in 7 (c7 3, c8 4; quotes not verbatim), was not needed in 1, and
was never skipped by the cost cap. Impact $0.206. Run as ten `--runs 1` invocations:
the `--runs 10` invocation stopped at its run 3 when ingestion raised
`StructuredCallError` (not caught), and wrote no summary.

### Selection: walk / candidates / hybrid / ECVT (n = 10)

<!-- reproduce: python scripts/reproduce.py hybrid -->

| set | arm | n | selection P | selection R | rerun R | new R | bug cases | cost $/run |
|---|---|---|---|---|---|---|---|---|
| v1 | walk | 1 | 0.259 | 0.241 | 0.0 | – | – | 0 |
| v1 | candidates | 10 | 0.299 | 1.0 | 1.0 | – | – | (hybrid's) |
| v1 | hybrid | 10 | 0.852 (0.767–0.923) | 0.793 (0.759–0.828) | 0.444 | – | – | 0.013 |
| v1 | ECVT | 10 | 0.687 (0.562–0.718) | 0.966 (0.897–1.0) | 0.834 | 0.848 | 5 /5 (4–5) | 0.028 |
| v2 | walk | 1 | 0.218 | 1.0 | 1.0 | – | – | 0 |
| v2 | candidates | 10 | 0.207 (0.132–0.303) | 1.0 (0.583–1.0) | 1.0 | – | – | (hybrid's) |
| v2 | hybrid | 10 | 0.739 (0.333–1.0) | 0.75 (0.5–0.75) | 0.75 | – | – | 0.012 |
| v2 | ECVT | 10 | 0.487 (0.308–0.75) | 0.75 (0.5–0.833) | 0.75 | 0.615 | 3 /3 (2–3) | 0.018 |
| all | candidates | 10 | 0.265 | 1.0 | 1.0 | – | – | (hybrid's) |
| all | hybrid | 10 | 0.808 | 0.768 | 0.619 | – | – | 0.027 |
| all | ECVT | 10 | 0.600 | 0.890 | 0.762 | 0.75 | 8 /8 (6–8) | 0.047 |

- **The tighter filter now filters, and over-filters.** The model dropped 1135
  candidates in 80 change-runs (M7-T0: 1). Precision rises from the pool's 0.265 to
  0.808; recall falls from 1.0 to 0.768. 89 of the drops were labelled scenarios:
  c3 53 (44 with "A refused transfer is not charged."), c8 25 (every c8 drop), c6 5,
  c1 4, c4 2.
- **ECVT** keeps the highest recall of the model arms (0.890) and the only new cases.
- `model_error`: 0 in both arms. Failed changes: ECVT c7 2, hybrid c7 1 and c8 1; their
  recorded spend $0.0037.

### Knowledge (M7-T2, $0)

`python scripts/knowledge_benchmark.py all --set all --out artifacts/change-m7b`

| hints | n | selection P | selection R | hinted / run |
|---|---|---|---|---|
| off | 8 | 0.576 (0.5–0.673) | 0.902 (0.854–0.951) | – |
| on | 8 | 0.576 | 0.902 | 0 |

26 signatures learned per run, 0 could hint: as expected, the wallet has at most two
changes of a kind. n = 8: the two ECVT runs where c7 failed have seven changes. The
replays changed c1 0, c2 5 (one newly failing), c3 18, c4 2, c5 2, c6 7, c7 2, c8 1 of
28 scenarios.

### a03 eval (3 runs)

<!-- reproduce: python scripts/reproduce.py a03-eval -->

73 % pooled (22 / 30; runs 70 / 80 / 70 %), **below the 80 % bar** (M7-T0: 83 %).
sg-001…003, 005, 007, 009, 010: 3 / 3 · sg-004: 1 / 3 · sg-006, sg-008: 0 / 3. Every
miss is a judged case. sg-006 still gets no verdict ("satisfies_rubric must be a
boolean, got None"); sg-008's judge text reads like a pass but scores a fail; the
runner keeps no full reasons. $0.109.

## M7-C (2026-12)

> Measured 2026-12-09 after #139: `artifacts/route/m7c-router/` and
> `artifacts/a03-m7c.json`. Wallet only, **on these 8 changes**. Selection and
> Knowledge are reported in [hybrid-selection](hybrid-selection.md) and
> [knowledge](knowledge.md).

### Router (ADR 0043, n = 10)

<!-- reproduce: python scripts/reproduce.py router -->

| router | v1 /5 median | v2 /3 median | all /8 median (mean) | `ask_human` right (c3) | `generate_delta` right | $ (10 runs) |
|---|---|---|---|---|---|---|
| rules | 4 | 2.5 | 6.5 (6.0) | 4 / 10 | 56 / 70 | 0 |
| rules + check | 2.5 | 1.5 | 4 (4.0) | 7 / 10 | 33 / 70 | 0.096 |
| always `generate_delta` | 4 | 3 | 7 (7.0) | 0 / 10 | 70 / 70 | 0 |

`check_wins` is **false** again. The check ran on 80 routes:
- It asked in 79 and failed in 1. M7-B failed in 7: c7 3, c8 4. The one M7-C failure
  is on c8, a quote with words added: "… answered with 404 on the transaction
  history." The quote fix in #139 closed the diff-mark failures.
- It asks where it should not: c2 10, c1 9, c6 8, c8 6 runs.
- `ingestion_failed` was 0, and the run finished in one invocation.

The rules alone vary from run to run (min 3, max 7), because they read the change record
the model ingests. Impact cost was $0.210. ADR 0043 is unchanged; ADR 0053 (M8-T13)
removes the check.

### a03 eval (3 runs)

<!-- reproduce: python scripts/reproduce.py a03-eval -->

| | pooled | runs |
|---|---|---|
| before #140 | 73 % (22 / 30) | 80 / 60 / 80 % |
| with #140 | **93 % (28 / 30)** | 100 / 100 / 80 %, **meets the 80 % bar** |

- **Before #140**, 7 of the 8 misses were the Haiku judge's replies stopped with
  `refusal` on every attempt (sg-006 3, sg-008 3, sg-004 1). They are not a03 output.
- **With #140**, such a case is graded once on `claude-sonnet-5-5`. That happened 4
  times, and all 4 passed.
- **The 2 remaining misses** are Haiku verdicts, both in run 3:
  - sg-006: two concurrency scenarios were judged to be one defect idea.
  - sg-007: the output invented `POST /nodes` setup writes on a read-only spec.
- **Cost**: Haiku $0.103, fallback $0.070.
