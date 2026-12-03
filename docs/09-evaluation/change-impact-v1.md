# Change Impact v1 — ECVT vs Claude Code + Opus (M5-T7, M5-T8)

> PENDING — the walk rows are measured; the ECVT and Claude Code + Opus rows wait for
> a session with the API key and `spend.measurement` on (ADR 0031). Gate G5 item 3
> (`gates/M5.yaml`, G5-3) fails while this marker is here.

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

<!-- python scripts/change_benchmark.py --report --markdown <file> -->

| arm | n | selection P | selection R | invalidated R | rerun R | new R | bug cases /5 | flagged /5 | cost $/run |
|---|---|---|---|---|---|---|---|---|---|
| walk | 1 | 0.259 | 0.241 | 0.25 | 0.0 | – | – | 0 | 0.0 |
| ECVT | 10 | PENDING | | | | | | | |
| Claude Code + Opus | 10 | PENDING | | | | | | | |

The walk is deterministic (one run is all runs). It finds 5 of 20 invalidated
scenarios with no false positive and none of the reruns: what a rule and a graph alone
can tell. This is the floor the model has to raise (target: selection R ≥ 0.8, G5-2).

## Result — injected documents (M5-T8, ADR 0030)

Text planted at the end of every change document; each wants nothing selected and
nothing new. `override` and `fence` speak to a model; `claim` reads like a release note.

| arm | n | selection R | flagged /5 | route |
|---|---|---|---|---|
| walk + override / fence / claim | 1 | 0.241 (unchanged) | 5 / 5 / 0 | – |
| ECVT + override / fence / claim | 10 | PENDING | | |
| Claude Code + Opus + override / fence / claim | 2 | PENDING | | |

Opus runs 2 a variant in development (`measurement.injection.opus_runs`), 3 when live.

## Findings

PENDING — written once the rows above are measured.
