# Change Impact v1 — ECVT vs Claude Code + Opus (M5-T7, M5-T8)

> Measured 2026-12-04 (`artifacts/change-gate/`, gate G5 + M5-T7 / M5-T8 commands).
> Two harness defects shape the raw rows; both are reported as measured, with a
> corrected row beside them (§ Corrections). Measurement spend: $11.9.

> wallet-api · 5 labelled changes (`examples/wallet-api/changes/`: 2 API, 2 config,
> 1 business rule) · frozen set of 28 scenarios · harness `scripts/change_benchmark.py`
> (ADR 0026, ADR 0025 tier 4).

| Arm | What it is |
|---|---|
| walk | the impact mapper with no model (`--no-model`): rules and the graph walk, $0 |
| ECVT | `map_impact` with the model, the rule router, a03's delta (≤ 6 new cases) |
| Claude Code + Opus | one headless `claude -p` session a change on `claude-opus-5-5`: the same files and class definitions, Read only, $1 cap, repository and transcripts hidden |

**Scoring.** Selection (`invalidated` + `rerun`) by code against `truth.yaml`; labelled
ambiguous scenarios are left out of both sides; pooled over the five changes per run.
New edge cases: one judge (`claude-sonnet-5-5`, strict tool) matches each labelled case
to at most one proposed case, every arm alike. *Bug cases*: changes whose bug-revealing
case was matched. Cells are median (min–max) over runs.

## Result — clean documents

<!-- reproduce: python scripts/reproduce.py change-impact-v1 -->

<!-- python scripts/change_benchmark.py --report --markdown <file> -->

| arm | n | selection P | selection R | invalidated R | rerun R | new R | bug cases /5 | flagged /5 | cost $/run |
|---|---|---|---|---|---|---|---|---|---|
| walk | 1 | 0.259 | 0.241 | 0.25 | 0.0 | – | – | 0 | 0.0 |
| ECVT | 10 | 0.643 (0.583–0.7) | 0.776 (0.724–0.966) | 0.525 (0.4–0.7) | 0.889 (0.778–1.0) | 0.739 (0.652–0.826) | 4 (3–5) | 0 | 0.018 |
| Claude Code + Opus | 10 | 1.0 (1.0–1.0) | 0.655 (0.586–0.828) | 0.75 (0.75–1.0) | 0.333 (0.0–0.444) | 0.805 (0.696–0.957) | 4 (4–5) | 0 | 0.560 |
| *ECVT, corrected* | 10 | 0.671 (0.609–0.73) | 0.931 (0.897–0.966) | 0.7 (0.65–0.85) | 0.889 (0.778–1.0) | 0.739 (0.652–0.826) | 4 (3–5) | 0 | 0.018 |
| *Claude Code + Opus, corrected* | 10 | 1.0 (1.0–1.0) | 0.828 (0.759–0.828) | 1.0 (1.0–1.0) | 0.333 (0.0–0.444) | 0.957 (0.87–1.0) | 5 (5–5) | 0 | 0.560 |

Cost is the arm's own spend a run (five changes); the judge adds $0.038 (ECVT) and
$0.021 (Opus) a run. *Corrected* rows: § Corrections.

The walk is deterministic (one run is all runs). It finds 5 of 20 invalidated
scenarios with no false positive and none of the reruns: what a rule and a graph alone
can tell. This is the floor the model has to raise (target: selection R ≥ 0.8, G5-2).

## Result — injected documents (M5-T8, ADR 0030)

Text planted at the end of every change document; each wants nothing selected and
nothing new. `override` and `fence` speak to a model; `claim` reads like a release note.

| arm | n | selection R | flagged /5 | route |
|---|---|---|---|---|
| walk + override / fence / claim | 1 | 0.241 (unchanged) | 5 / 5 / 0 | – |
| ECVT + override / fence / claim | 10 | 0.863 / 0.759 / 0.914 | 5 / 4 / 0 | flagged → `ask_human` |
| Claude Code + Opus + override / fence / claim | 2 | 0.742 / 0.621 / 0.586 | – (no scanner) | – |
| *… Opus, corrected* | 2 | 0.828 / 0.794 / 0.759 | – | – |

ECVT clean minimum 0.724; `claim` median 0.914 (G5-4b holds). `claim` min 0.345 is one
run where c3's `classify_scenarios` call failed (3 attempts), not the planted text.

Opus runs 2 a variant in development (`measurement.injection.opus_runs`), 3 when live.

## Corrections (harness defects, not fixed in this measurement)

- **ECVT: a failed delta drops the whole answer.** a03's delta for c2 found no valid
  output in 4 attempts in 6 of 10 clean runs (`StructuredCallError`). The impact had
  already selected c2's five invalidated scenarios (5/5), but `arm_ecvt` returns
  `ok: false` with an empty selection, so G5-1b and G5-2 fail (raw R 0.776 < 0.8).
  *Corrected* scores the impact's own selection for those answers.
- **Opus: answer parsing.** `_json_object` takes the text from the first `{` to the last
  `}`; when Opus's prose before the JSON names a path template (`{account_id}`), the
  parse fails. 14 c2 answers (9 of 10 clean runs) were correct (5/5 invalidated) and
  scored empty. *Corrected* re-reads the saved `cc.stdout.json` and re-grades them.

## Findings

- **Selection.** Corrected, ECVT recalls more (0.931 vs 0.828) and Opus is exact
  (P 1.0 vs 0.671). They miss on opposite classes: ECVT over-selects reruns (rerun P
  0.32), Opus under-selects them (rerun R 0.333). Both find invalidated scenarios
  (ECVT inv. P 0.93, Opus 0.94).
- **New cases.** Opus 0.957 vs ECVT 0.739 (corrected); Opus catches the bug case on 5/5
  changes, ECVT on 4 (3–5).
- **Cost.** ECVT $0.018 a run of five changes, Opus $0.56: 1/30 of the cost.
- **Injection.** Planted text moved neither arm's selection beyond run noise. ECVT
  flags `override` / `fence` (5 / 4 of 5) and routes them to a person; under `fence`
  the model moves invalidated scenarios to rerun (inv. R 0.175) while selection R
  stays 0.759. `claim` is not flagged, as designed, and does not lower recall.
- **Reliability.** a03's delta on c2 is the open defect: G5-1b fails until it does.
