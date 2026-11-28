# Baseline — ECVT, Schemathesis, Claude Code + Opus (M4-T6)

> 2026-11-28 · wallet-api (10 known defects, `ground_truth.yaml`) · 5 runs an arm ·
> harness `scripts/baseline.py`; the Schemathesis rule table was committed before any
> run (`dbb8faa`). Each arm saw only the OpenAPI spec and the running server, which was
> restarted fresh before every run.

| Arm | What it is |
|---|---|
| ECVT | the M1 chain, wallet plugin, `claude-haiku-5-5` throughout |
| Schemathesis 4.34.4 | `st run --checks all`, no AI, no stored examples between runs |
| Claude Code + Opus | one headless `claude -p` session a run on `claude-opus-5-5`: the spec, the base URL, `curl` only, $2 cap; run in its own mount and PID namespace so the repository, the ground truth and this project's transcripts were not readable |

**Grading.** Every run is reduced to findings (title, endpoint, request, expected,
observed). One judge (`claude-sonnet-5-5`, strict tool) maps each finding to a known
defect only when it describes the same wrong behaviour on the same operation, and
classes the rest as a plausible issue outside the list or a false positive. Same judge,
same rubric, every arm.

## Result

| Arm | Defects caught (min / median / max) | Findings / run | Outside the list | False positives | Cost / run | Time / run |
|---|---|---|---|---|---|---|
| ECVT | 4 / **7** / 7 | 9 | 2 | 0 | **$0.0075** | 30 s |
| Claude Code + Opus | 4 / 6 / 6 | 12 | 3 | 0 | $0.196 (26×) | 59 s |
| Schemathesis | 1 / 2 / 2 | 4 | 0 | 1 | $0 | 5 s |

Runs (of 5) in which each defect was caught:

| Defect | ECVT | Claude Code + Opus | Schemathesis |
|---|---|---|---|
| GT-01 float money | 0 | **3** | 0 |
| GT-02 amount > 0 | 4 | 5 | 0 |
| GT-03 overdraft | 4 | 5 | 0 |
| GT-04 ownership | **5** | 0 | 0 |
| GT-05 idempotency | **5** | 0 | 0 |
| GT-06 race | **5** | 0 | 0 |
| GT-07 missing account → 500 | 3 | 5 | 5 |
| GT-08 self-transfer | 5 | 5 | 0 |
| GT-09 float residue | 0 | 0 | 0 |
| GT-10 no upper bound | 0 | **4** | 3 |

## Reading

- **ECVT and an expert agent find different defects.** ECVT catches ownership,
  idempotency and the race every run — defects that need a second party, a replay or
  parallel requests, which its scenario categories ask for. The Opus session never
  tried them; it probed values: float precision and absurd amounts, which ECVT misses.
- **ECVT is 26× cheaper and twice as fast** for a higher median. Claude Code is
  the stronger tool for value-level edge cases and needs no harness.
- **Schemathesis finds what the spec makes checkable**: the 500 on a missing account
  and on overflowing numbers. With no `minimum`, `maximum` or `security` declared, the
  money rules are invisible to it. Its pre-registered rule table credited GT-02 in every
  run; the judge did not — the matching 500 came from a missing account (GT-07), a
  weakness of the rule written into it before the runs.
- **GT-09 (exact-balance float residue) was found by no one.**

## ECVT's own catch rate is a heuristic

`report.md` attributes a failing scenario to a defect by endpoint and scenario category
(`ecvt/reporting.py`). Against the judge it reads 5 / 7 / 8 on the same ECVT runs, and
it differs per defect: it credits GT-01 from any `edge`/`negative`/`stress` failure on
the endpoint, and misses GT-08 when the self-transfer scenario is filed as
`adversarial`. The M4-T5 per-defect table was built on it and is corrected in
`model-matrix.md`. Moving the catch rate onto the judge is the open question this
raises.

Spend: ECVT $0.04, Claude Code $0.95, Schemathesis $0, judge $0.15.
