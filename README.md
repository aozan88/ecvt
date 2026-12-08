# ECVT

**ECVT measures AI-generated tests against ground truth — and next, what a domain change breaks.**

AI Quality Engineering Platform · Multi-agent edge-case validation.

ECVT (Edge Case Validation Toolkit) validates existing AI-based or classic
software systems before and after production — generating edge cases,
verifying acceptance criteria, tracking regression, and producing
audience-specific reports. It does **not** generate software (unlike
MetaGPT / CrewAI); it measures software quality.

## Quick Start

1. Choose your OS guide: [Windows](setup/Windows.md) | [Mac](setup/Mac.md) | [WSL](setup/WSL.md)
2. Install Claude tooling: [Claude.md](setup/Claude.md) + [Cursor.md](setup/Cursor.md)
3. Run n8n: [n8n.md](setup/n8n.md) + [Docker.md](setup/Docker.md)
4. Configure environment: [Environment.md](setup/Environment.md)
5. Hello query: `python scripts/hello_claude.py`

Stuck? See [Troubleshooting](setup/Troubleshooting.md).

## Run it

```bash
pip install -r requirements.txt                      # Python 3.11+
uvicorn app:app --app-dir examples/wallet-api --port 8000 &   # demo target, 10 known bugs
ecvt run --manager --target examples/wallet-api --report
```

The Manager classifies the request, plans the stages, and runs Domain Intelligence →
Scenario Generator → Execution → Evaluation. Output lands in `artifacts/runs/<run_id>/`:
`state.json`, one JSON artifact per stage, `scenarios/executions/scores.jsonl`, `run.json`
(tokens, cost, Manager turns) and `report.md` with the catch rate against
`ground_truth.yaml`. `ecvt run` without `--manager` is the M1 fixed chain
(the default: ~$0.01 and 20–40 s per run).

In a browser: `ecvt serve`, then open http://localhost:8090/ — pick a target and
plugin, start a run, watch its steps, open the Business and Dev reports, browse
past runs. n8n calls the same server ([setup/n8n.md](setup/n8n.md)). Its *Change impact*
view draws a change flow (`ecvt impact … --before-url … --after-url …`, in
`runs/change-<id>/`) left to right: the change, the elements it touches, the
scenarios (`invalidated` / `rerun` / `new`) and what the replay saw; click any box
for its evidence and reason.
Runs from the page are off unless `spend.page_runs` is on in `ecvt-settings.yaml`
(the same file gates the measurement scripts): a public page spends nothing.
Without installing anything: the [Run Explorer](https://aozan88.github.io/ecvt/explorer/)
shows the twenty graded runs behind the figures below, request by request.

Evals: `python scripts/eval_runner.py agents/<aNN_*>/eval_dataset.jsonl` (bar: 80%).

## Pipeline

```
Manager → Domain Intelligence → Scenario Generator → Execution → Evaluation
          → (v1.2) Acceptance · Regression → (v1.3) Reporting → (v2.0) Knowledge
```

Domain-agnostic, plugin-based. See [docs/02-architecture](docs/02-architecture/architecture.md).

## Agents (MVP = 5 of 9)

| Code | Agent | Version |
|------|-------|---------|
| 01 | Manager — [spec](docs/03-agents/manager.md) | MVP (M2) |
| 02 | Domain Intelligence — [spec](docs/03-agents/domain-intelligence.md) | MVP (M2) |
| 03 | Scenario Generator | MVP (M1) |
| 04 | Acceptance | v1.2 (M5) |
| 05 | Execution | MVP (M1) |
| 06 | Evaluation | MVP (M1) |
| 07 | Regression | v1.2 (M5) |
| 08 | Reporting | v1.3 (M6) |
| 09 | Knowledge | v2.0 (M7) |

## Status

**v1.3.1 — M0–M6 closed.** Seven of nine roles run: Manager (01), Domain Intelligence
(02), Scenario Generator (03), Execution (05), Evaluation (06), Regression (07) and
Reporting (08), behind a plugin layer (`rest_api`, `wallet`). The `ecvt-eval` MCP server scores
rules, every run writes Dev + Business reports and can be traced to any OpenTelemetry
backend, and `ecvt serve` gives a browser UI and the n8n trigger.

M5 adds **Change Impact v1** on API and config changes: a change becomes a typed
record, the impact mapper walks the domain graph to the scenarios it invalidates or
re-runs, a03 writes new edge cases for the change alone, a07 diffs the runs before
and after. On five labelled changes, n = 10
([change-impact-v1](docs/09-evaluation/change-impact-v1.md)):

| Arm | Selection P / R | New-case R | $ a run |
|---|---|---|---|
| ECVT | 0.643 / 0.776 (corrected R 0.931) | 0.739 | 0.018 |
| Claude Code + Opus | 1.0 / 0.655 (corrected R 0.828) | 0.805 | 0.56 |

Gate G5 is not all green: a03's delta fails on c2 in 6 of 10 runs; that check moves
to G6-1b.

M6 extends it to **schema, decision and integration changes**, and replays seven real
changes of a private system (only aggregate rates published,
[ikys-replay](docs/09-evaluation/ikys-replay.md)): selection P 0.582 / R 0.707 with the
model, P 0.379 / R 1.0 for the model-free walk. The delta and classification
failures G6-1b left were fixed in 1.3.1 (n = 10: c2 0–1, c6 0, c8 0 failed runs).

Gate G4 (2026-11-29, wallet-api, 10 runs each, judge-graded):

| Measure | Result |
|---|---|
| `ecvt run --manager` completed | 10 / 10 |
| a03 scenario set valid on the first attempt | 9 / 10 |
| Known defects caught, Manager (min / median / max) | 4 / 5 / 7 |
| Known defects caught, fixed chain | 4 / 5 / 7 |
| Over 20 judge-graded chain runs | median 6 of 10, range 4–7 |

The 20-run median equals a Claude Code + Opus session's (6, n = 5), at 1/26 of the
cost, with different defects found ([baseline](docs/09-evaluation/baseline.md)).
Details: [CHANGELOG](CHANGELOG.md).

Decisions are ADRs under [docs/11-decisions](docs/11-decisions/); the plan is not
revised.

## What's next: Change Impact

Systems change every week; a test suite that does not follow is wrong a week after it
is written. From M5 the headline measurement is what a domain change breaks
([ADR 0026](docs/11-decisions/0026-change-impact-direction.md)):

- **Five kinds of change** as input: an API diff, a database schema change, a config
  flag, a business decision, an integration document.
- **Every existing scenario classified** as invalidated, to re-run, or untouched, plus
  the new edge cases the change calls for.
- **Scored against labelled answers** with precision and recall, n ≥ 10 per arm,
  against a single Claude Code + Opus session as baseline.
- **a02's DomainModel as the traceability index** from domain elements to the
  scenarios that depend on them.

Milestone by milestone: [ROADMAP.md](ROADMAP.md).

## Limitations

- **One demo domain.** Every figure above comes from `examples/wallet-api`, a small
  API with ten defects we seeded. The only third-party target so far is a local Swagger
  Petstore (four defects, confirmed by hand).
- **Static benchmark.** The target never changes, so nothing here yet shows that ECVT
  follows a change — that is the next phase, not a result.
- **Haiku by default.** Every role runs on Claude Haiku. Larger models were measured
  only for scenario generation (Opus adds float-precision cases at 23× the cost).
- **A model grades the runs.** Findings are mapped to known defects by a judge model
  (Claude Sonnet) under one fixed rubric; the grading is not done by hand.
- **Wide spread.** One run catches 4 to 7 of 10 on unchanged code; compare with
  `scripts/n_run.py` over many runs, never single runs.
- Four roles are not built yet: Acceptance (04), Regression (07), Reporting (08),
  Knowledge (09). No resume after a failed run; no demo video (ADR 0015).
