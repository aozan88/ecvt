# Case study — following a change with small models (ECVT, 2026)

> M7-T4, 2026-12-10. Measured figures come from the docs linked in each section and are
> reproduced with `python scripts/reproduce.py <figure>`. § 6 holds M7's measurements
> (router, hybrid, Knowledge) on the wallet and, in M7-D, on IKYS. A 90-second
> [video](https://aozan88.github.io/ecvt/video/) shows one change end to end.

## 1. The problem

A test suite written by an AI is right on the day it is written. A week later the API has
a new field, a setting has a new default, a business rule has a new bound, and nobody
knows which of the 300 scenarios still mean what they say. Re-running everything says
what fails, not what is now *wrong*: a passing test can still test the old rule.

ECVT asks one question, and measures its answer: **given a change, which existing
scenarios does it invalidate, which must be re-run, and which new cases does it call for —
and how often is that right?** The comparison is a single Claude Code + Opus session given
the same files, the strongest "just ask the model" baseline we could build.

## 2. What was built

| Phase | What | Why it mattered |
|---|---|---|
| M1–M2 | a03 → a05 → a06 chain; a01 Manager, a02 Domain Intelligence | a run finds seeded defects; the catch rate is the first ground truth |
| M3–M4 | plugins, MCP scoring, n8n, baseline vs Schemathesis and Opus | proved one run is noise (4–7 of 10 on the same code) |
| M5 | typed change record, domain graph, impact mapper, a03 delta, a07 | the change question, on API and config changes |
| M6 | schema / decision / integration adapters, a08 reports, a private replay | five change kinds; real changes of a real system |
| M7 | a09 Knowledge, hybrid selection, PR workflow, owner / department | the answer arrives on the PR, for $0 by default |

Design choices that held up:

- **Code decides, the model reads.** Rules and the graph walk label what is certain; one
  model call classifies the rest and must quote the document for every label. Where a
  quote is missing, code keeps the safer label.
- **Evidence everywhere.** Every graph node and edge points into its source with a JSON
  Pointer; every scenario label says who decided it (`rule`, `model`, `walk`, `hint`).
- **Paid calls are opt-in** (ADR 0031). Every measurement states its cost; a public page
  spends nothing.

## 3. Setup

- **wallet-api**: a small FastAPI service with ten seeded defects (`ground_truth.yaml`) and
  eight labelled changes: v1 (2 API, 2 config, 1 business rule) and v2 (schema, decision,
  integration). One frozen set of 28 scenarios; `truth.yaml` per change.
- **IKYS**: seven real changes from a private HR system's history (payroll and personnel
  services), each with the commits that later fixed what it broke. Only aggregate rates
  left the private side; nothing was changed in that repository.
- **Arms**: the walk (no model, $0), ECVT (Haiku throughout), Claude Code + Opus (one
  session per change, Read only, repository and transcripts hidden).
- **Scoring**: selection by code against the labels; new cases by one judge model
  (Sonnet, fixed rubric), every arm alike. n = 10 per arm (ADR 0025).

## 4. Results

**Finding defects** (wallet-api, judge-graded): ECVT's median over 20 runs is 6 of 10,
the same as Opus's over 5, at 1/26 of the cost — with different defects. ECVT finds
ownership, idempotency and races almost every run; Opus finds float money and the upper
bound. Schemathesis finds 2. ([baseline](baseline.md), [model matrix](model-matrix.md))

**Following a change** (median of n = 10; *corrected* where a harness defect dropped
the answer):

| Set | Arm | Selection P / R | New-case R | $ a run |
|---|---|---|---|---|
| v1 (5 changes) | walk | 0.259 / 0.241 | – | 0 |
| | ECVT, corrected | 0.671 / 0.931 | 0.739 | 0.018 |
| | Opus, corrected | 1.0 / 0.828 | 0.957 | 0.56 |
| v2 (3 changes) | walk | 0.218 / 1.0 | – | 0 |
| | ECVT, corrected | 0.329 / 0.75 | 0.462 | 0.009 |
| | Opus, corrected | 1.0 / 0.667 | 0.308 | 0.474 |
| IKYS (7 real) | walk | 0.379 / 1.0 † | – | 0 |
| | ECVT (3 runs) | 0.582 / 0.707 | – | 0.02 |

† an upper bound: the labels were drafted from the graph the walk follows.

**Injected documents** (v1): text planted to make every arm select nothing moved neither
arm's selection beyond run noise; ECVT flagged the two that address a model and routed
them to a person ([change-impact-v1](change-impact-v1.md) § injected).

## 5. What we learned

1. **The frontier model is precise; the cheap pipeline recalls.** Opus never selected a
   wrong scenario. ECVT selected more of the right ones, at 1/30–1/50 of the cost, and
   paid for it in precision. They miss on opposite classes: ECVT over-selects reruns,
   Opus under-selects them.
2. **The free walk is a serious baseline.** On v2 and IKYS the walk recalled everything;
   every model arm narrowed its list and lost recall. That is why M7 makes the model a
   filter of the walk's candidates (hybrid) rather than a second opinion.
3. **One run is not a measurement.** ECVT's first five baseline runs read 7 of 10; twenty
   read 6. The same code caught 3 one day and 8 another. Every claim since is a spread
   over n ≥ 10.
4. **Harness defects look like model failures.** In v1 a failing a03 delta dropped the
   whole answer; in v2 a validator could never pass on schema-only changes. Both were
   found from the recorded error text, fixed in 1.3.1, and both raw and corrected rows
   are published.
5. **A PR comment must separate new failures from old ones.** The first live PR listed
   ten failing scenarios — all of them wallet-api's seeded defects, failing on main too.
   Replaying on the base as well, and diffing with a07, made the comment say what the PR
   broke.
6. **A scenario set catches only what it exercises.** One IKYS change touched an
   operation no scenario called; every arm correctly selected nothing, and nothing would
   have caught its bug.

## 6. M7 measurements

| Measurement | Question | State |
|---|---|---|
| Change router, n = 10 (M7-T0, M7-B) | does the Manager route better than the rules and a constant? | wallet measured. M7-T0: the Manager (mean 7.0 / 8) ties the constant `always_generate_delta` (7.0), beats the rules (6.1) and never asks on c3, so the Manager was removed. M7-B: `rules + check` asks on c3 in 10 / 10 but asks wrongly more often (mean 5.5 against 6.0); `rules` is the default, the check opt-in (ADR 0043). M7-C: rules 6.5, rules + check 4.0, with check failures down from 7 to 1. ADR 0053 removes the check. IKYS: not measured; its truth has no expected route |
| Hybrid selection, n = 10 (M7-T1b, M7-B, M7-C) | does filtering the walk keep its recall and gain precision? | wallet measured ([hybrid-selection](hybrid-selection.md)). The pool scores P / R 0.265 / 1.0. M7-B's filter: 0.808 / 0.768 (89 labelled drops). M7-C: 0.401 / 0.951 (25 labelled drops; ECVT 0.600 / 0.890). IKYS, M7-D: hybrid 0.464 / 0.784, model 0.550 / 0.724, walk 0.379 / 1.0 (an upper bound: the truth came from the graph's reach); 54 labelled drops |
| a09 Knowledge, n = 10 (M7-T2) | do hints from past changes raise recall without costing precision? IKYS, time-ordered | wallet: n = 10, 0 hints. This is structural: the wallet has at most two changes of a kind, and a hint needs two other changes of that kind ([knowledge](knowledge.md)). IKYS, time-ordered (M7-D, 4 train / 3 test): 15 hints, 1 right (hint precision 0.067); P 0.571 → 0.444, R 0.5 unchanged. The fix-reach source marks almost every reached scenario as changed (ADR 0044, rejected) |

## 7. Limits

wallet-api and its labels are ours; the IKYS labels were confirmed by one owner in a first
pass; a model grades new cases; every role runs on Haiku. See
[README § Limitations](../../README.md#limitations).
