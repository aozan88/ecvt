# ECVT

**ECVT tells you which tests a change breaks, writes the ones it calls for — and measures
how often it is right.**

ECVT (Edge Case Validation Toolkit) is a multi-agent QA platform on the Claude Agent SDK.
It validates software that already exists, from its contract, its schema and its
documents, before and after a change. It does **not** generate software (unlike MetaGPT /
CrewAI); it measures software quality. Domain-agnostic: system-specific logic lives in
`plugins/`.

| It does | How | Since |
|---|---|---|
| Finds edge cases in a running API | a03 writes scenarios, a05 runs them, a06 grades them against known defects | v1.0 |
| Follows a change | a typed change record → the domain graph → each scenario `invalidated` / `rerun` / `untouched`, plus new cases for the change alone | v1.2–1.3 |
| Runs on every PR | `impact-on-pr.yml`: impact comment + replay of the affected scenarios, $0 by default; today for changes under `examples/wallet-api/**` | M7 |

**Watch:** [ECVT in 90 seconds (video)](https://aozan88.github.io/ecvt/video/): a change in a chain of
steps, a PR that removes an endpoint, the tests ECVT names, and the measured results. Then the
[case study](docs/09-evaluation/case-study.md).

## Quick start

```bash
pip install -r requirements.txt                                # Python 3.11+
uvicorn app:app --app-dir examples/wallet-api --port 8000 &    # demo target, 10 seeded defects
ecvt run --target examples/wallet-api                          # M1 chain, ~$0.01, 20–40 s
ecvt run --manager --target examples/wallet-api --report       # through the Manager (a01 → a02 → …)
```

A run writes `artifacts/runs/<run_id>/`: one artifact per stage, `run.json` (tokens,
cost, turns) and `report.md` with the catch rate against `ground_truth.yaml`. Setup
guides per OS, n8n and Docker: [setup/](setup/). Paid calls are off by default
(ADR 0031): runs from the page and measurements need `spend.*` in
`ecvt-settings.local.yaml` or `ECVT_ALLOW_MEASUREMENT=1`.

**In a browser:** `ecvt serve`, then http://localhost:8090/ — start a run, watch its steps,
read the Dev and Business reports, open a change flow box by box. Without installing
anything: the [Run Explorer](https://aozan88.github.io/ecvt/explorer/) (twenty graded
runs, request by request) and the [Domain Map](https://aozan88.github.io/ecvt/map/).

## Follow a change

```bash
C=examples/wallet-api/changes/c2-history-endpoint
S=examples/wallet-api/scenarios/frozen-v1.jsonl
ecvt change $C                                            # typed change record
ecvt impact --change $C --scenarios $S --no-model         # walk only, $0
ecvt impact --change $C --scenarios $S --selection hybrid # walk candidates, the model filters
ecvt knowledge runs/change-*/ -o runs/knowledge.json      # a09 learns from past flows ($0)
ecvt impact --change $C --scenarios $S --knowledge runs/knowledge.json
ecvt impact --change $C --scenarios $S --delta \
  --before-url http://localhost:8001 --after-url http://localhost:8000   # the whole flow
ecvt report runs/change-<id>/                             # Dev, QA and Business reports
```

Five change kinds: API diff, database schema, config flag, business decision, integration
document. Every element on the way carries its evidence; every scenario its label, who
decided it (`rule`, `model`, `walk`, `hint`) and why.

| Selection | What picks the scenarios | Cost |
|---|---|---|
| walk (`--no-model`) | rules and the graph walk; high recall, low precision | $0 |
| model (default) | rules first, then one model call classifies with quotes | ~$0.004 a change |
| hybrid | the walk's candidates; the model may only drop one, quoting why | about the same |

## On every pull request

`.github/workflows/impact-on-pr.yml` runs on PRs that touch `examples/wallet-api/**`:
the base commit's contract, settings and schema are diffed against the head, the walk maps
the impact, the `rerun` scenarios are replayed on base **and** head, and a07's diff splits
what the PR newly broke from what already failed. One comment is kept up to date.

| Switch | Effect |
|---|---|
| default | walk + replay, $0, no secret |
| label `impact:model` | the model classifies, capped at `ECVT_PR_MAX_USD` (default $0.25) |
| label `impact:delta` or var `ECVT_PR_DELTA=1` | a03's new cases, cached by the diff's hash |
| fork PR | no step that names a secret runs; the result goes to the job summary (a test enforces it) |

A scheduled run replays the frozen set on main every night.

**On your repository:** the same check is a GitHub Action (`uses: aozan88/ecvt@<sha>`,
[`action.yml`](action.yml)), a GitLab or Azure DevOps job ([`templates/ci/`](templates/ci/)), a
container (`ghcr.io/aozan88/ecvt`), or four `ecvt pr` commands with no CI at all. Your
`ecvt.yaml` names the target's files. Install, inputs and the supply-chain checks
(pinned actions, SBOM, vulnerability and licence scans, DCO):
[setup/distribution.md](setup/distribution.md).

## Architecture

```mermaid
flowchart LR
  M[a01 Manager] --> D[a02 Domain Intelligence] --> S[a03 Scenario Generator]
  S --> E[a05 Execution] --> V[a06 Evaluation]
  C[change folder] --> G[(domain graph)] --> I[impact mapper]
  I --> S
  I --> R[a07 Regression] --> P[a08 Reporting]
  K[a09 Knowledge] -.hints.-> I
  R -.past flows.-> K
```

The diagram set (system, change flow, domain graph, PR workflow, selection) is in
[docs/02-architecture/diagrams](docs/02-architecture/diagrams/README.md); the full text in
[architecture.md](docs/02-architecture/architecture.md). Decisions are ADRs under
[docs/11-decisions](docs/11-decisions/).

| Code | Agent | State |
|---|---|---|
| 01 | Manager — [spec](docs/03-agents/manager.md) | built (M2); plans `ecvt run` (change routing is code + a capped check, ADR 0043) |
| 02 | Domain Intelligence — [spec](docs/03-agents/domain-intelligence.md) | built (M2) |
| 03 | Scenario Generator — [spec](docs/03-agents/scenario-generator.md) | built (M1); change delta (M5) |
| 04 | Acceptance — [spec](docs/03-agents/acceptance.md) | scaffold only |
| 05 | Execution — [spec](docs/03-agents/execution.md) | built (M1) |
| 06 | Evaluation — [spec](docs/03-agents/evaluation.md) | built (M1); `ecvt-eval` MCP server |
| 07 | Regression — [spec](docs/03-agents/regression.md) | built (M5) |
| 08 | Reporting — [spec](docs/03-agents/reporting.md) | built (M6) |
| 09 | Knowledge — [spec](docs/03-agents/knowledge.md) | built (M7); 0 hints on the wallet (structural), 1 of 15 right on IKYS (time-ordered) |

Agent evals: `python scripts/eval_runner.py agents/<aNN_*>/eval_dataset.jsonl` (bar: 80%).

## Results

**v2.1.0, M0–M8 closed** ([ROADMAP](ROADMAP.md), [CHANGELOG](CHANGELOG.md)).
The story behind the numbers: [case study](docs/09-evaluation/case-study.md).

**Finding defects** (wallet-api, 10 seeded defects, judge-graded):

| Measure | Result |
|---|---|
| Manager vs fixed chain, n = 10 each (min / median / max) | 4 / 5 / 7 and 4 / 5 / 7 |
| ECVT over 20 graded chain runs | median 6, range 4–7, ~$0.008 a run |
| Claude Code + Opus session, n = 5 | median 6, $0.196 a run (26×), different defects |

**Following a change** (selection = `invalidated` + `rerun`; median over n = 10):

| Set | Arm | Selection P / R | New-case R | $ a run |
|---|---|---|---|---|
| v1: API, config, rule (5) | ECVT | 0.643 / 0.776 (corrected R 0.931) | 0.739 | 0.018 |
| | Claude Code + Opus | 1.0 / 0.655 (corrected R 0.828) | 0.805 | 0.56 |
| v2: schema, decision, integration (3) | ECVT, corrected | 0.329 / 0.75 | 0.462 | 0.009 |
| | Claude Code + Opus, corrected | 1.0 / 0.667 | 0.308 | 0.474 |
| IKYS: 7 real changes of a private system | ECVT (3 runs) | 0.582 / 0.707 | – | 0.02 |
| | walk | 0.379 / 1.0 (an upper bound, see below) | – | 0 |
| | ECVT model, M7-D (10 runs) | 0.550 / 0.724 | – | 0.019 |
| | hybrid, M7-D (10 runs) | 0.464 / 0.784 | – | 0.020 |

*Corrected* rows score the impact's own selection where a harness defect dropped the
answer; both are in the docs. Opus is more precise; ECVT recalls more of the affected
scenarios at 1/30–1/50 of the cost. New-case recall splits: Opus ahead on v1, ECVT on v2.
M7-C, all 8 changes, n = 10: hybrid scores P / R 0.401 / 0.951 against ECVT's 0.600 / 0.890 ([hybrid](docs/09-evaluation/hybrid-selection.md)).
Router: `rules`, code only (median 6–6.5 / 8). `rules + check` asked more often than it helped and was removed (ADR 0043, 0053).

## Reproduce

Every figure above is one command; it prints its steps without `--run`, and paid steps
stop at the spend gate. `python scripts/reproduce.py --check` (CI) holds this table, the
docs and the scripts' flags together.

| Figure | Command | Cost | Doc |
|---|---|---|---|
| Manager vs chain (G4) | `python scripts/reproduce.py gate-g4` | ~$0.5 | [CHANGELOG 1.1.0](CHANGELOG.md) |
| Baseline, three arms | `python scripts/reproduce.py baseline` | ~$1.2 | [baseline](docs/09-evaluation/baseline.md) |
| ECVT n = 20: caught, findings, false positives | `python scripts/reproduce.py explorer` | $0 | [baseline](docs/09-evaluation/baseline.md) |
| a03 model matrix | `python scripts/reproduce.py model-matrix` | ~$1.5 | [model-matrix](docs/09-evaluation/model-matrix.md) |
| Change impact v1 | `python scripts/reproduce.py change-impact-v1` | ~$12 | [change-impact-v1](docs/09-evaluation/change-impact-v1.md) |
| Change impact v2 | `python scripts/reproduce.py change-impact-v2` | ~$6 | [change-impact-v2](docs/09-evaluation/change-impact-v2.md) |
| IKYS replay | `python scripts/reproduce.py ikys-replay --manifest …` | ~$0.07 | [ikys-replay](docs/09-evaluation/ikys-replay.md) |
| M7 selection: walk / ECVT / hybrid / candidates | `python scripts/reproduce.py hybrid` | ~$0.7 | [hybrid-selection](docs/09-evaluation/hybrid-selection.md) |
| a09 Knowledge, hints on / off | `python scripts/reproduce.py knowledge` | ~$0.5 | [knowledge](docs/09-evaluation/knowledge.md) |
| Change router (M7-T0) | `python scripts/reproduce.py router` | ~$0.4 | [change-impact-m7](docs/09-evaluation/change-impact-m7.md) |
| a03 eval, 3 runs | `python scripts/reproduce.py a03-eval` | ~$0.11 | [change-impact-m7](docs/09-evaluation/change-impact-m7.md) |
| IKYS walk / hybrid / model, n = 10 (M7-D) | `python scripts/reproduce.py ikys-m7 --manifest …` | ~$0.4 | [hybrid-selection](docs/09-evaluation/hybrid-selection.md) |
| IKYS Knowledge, time-ordered (M7-D) | `python scripts/reproduce.py ikys-knowledge --manifest …` | $0 | [knowledge](docs/09-evaluation/knowledge.md) |
| Second real repo, own tests (M8-T12) | `python scripts/reproduce.py real-repo --manifest …` | ~$0.5 | [real-repo](docs/09-evaluation/real-repo.md) |
| a09 eval | `python scripts/reproduce.py a09-eval` | $0 | [eval set](agents/a09_knowledge/eval_dataset.jsonl) |

The IKYS replay needs the private manifest, which never enters this repository; only its
aggregate rates do (`ikys-replay-rates.json`).

## Limitations

- **IKYS recall is an upper bound.** The truth was drafted from the same graph the walk
  follows, so the walk's recall (1.0) holds by construction, and the scenario set was
  written near the changed code (24 of 25 labels sit in that focus set). Read the walk's
  precision and ECVT's precision / recall as the measurement; one owner confirmed the
  labels in a first pass.
- **Small benchmarks.** wallet-api is a small API with ten defects and eight labelled
  changes we wrote; the only third-party targets are a local Swagger Petstore and the
  seven IKYS changes. Rates move with one scenario.
- **A model grades.** Findings and new cases are matched to labels by one judge model
  (Claude Sonnet, fixed rubric), not by hand.
- **Wide spread.** One run catches 4 to 7 of 10 on unchanged code; compare spreads over
  `n_run.py` runs, never single runs.
- **Haiku by default.** Every role runs on Claude Haiku; larger models were measured only
  for scenario generation.
- **a03's eval leans on a second grader.** Without the judge fallback it reads 73 %, below
  its 80 % bar: Haiku refuses to grade two of its cases. With the fallback it reads 93 %
  ([scenario generator](docs/03-agents/scenario-generator.md) § 6).
- **Not measured yet:** the router on IKYS (its truth has no expected route). The router's
  open-case check was measured and removed (ADR 0053). a09's hints are 0 on the wallet
  by construction: it has at most two changes of a kind. On IKYS, time-ordered, 1 of 15
  hints was right, so IKYS gets none ([knowledge](docs/09-evaluation/knowledge.md), ADR 0044). Acceptance (a04) is a
  scaffold, and a failed run cannot be resumed.
