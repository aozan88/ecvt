# Model matrix — a03 Scenario Generator (M4-T5)

> 2026-11-28 · wallet-api, wallet plugin, M1 chain · `scripts/n_run.py --runs 5
> --scenario-model <model>` · only a03's model varies; the judge (a06) stays on
> `claude-haiku-5-5`, judge policy `invariants` (ADR 0023). Each model at its API
> defaults (Sonnet 5.5 and Opus 5.5 think adaptively; forced `tool_choice` becomes
> `auto` there, ADR 0019/0020).

## Result

| a03 model | Catch rate min / median / max | First-attempt valid | Cost / run (median) | of which a03 | Wall clock |
|---|---|---|---|---|---|
| `claude-haiku-5-5` | 6 / 7 / 8 | 5/5 | **$0.0079** | $0.0037 | 29 s |
| `claude-sonnet-5-5` | 7 / 7 / 8 | 5/5 | $0.095 (12×) | $0.091 | 58 s |
| `claude-opus-5-5` | 7 / **8** / 9 | 5/5 | $0.183 (23×) | $0.179 | 71 s |

Every run completed; 14 scenarios a run on every model; strict tool use held on all
three (no correction turn in 15 generations). Total spend $1.48, plus $0.32 of pilots.

## Which defects

Runs (of 5) in which each known defect was caught:

| Defect | Haiku | Sonnet | Opus |
|---|---|---|---|
| GT-01 … GT-06 (float money, amount > 0, overdraft, ownership, idempotency, race) | 5 | 5 | 5 |
| GT-07 missing account raises KeyError | 3 | 4 | 5 |
| GT-08 self-transfer not blocked | **0** | 1 | **3** |
| GT-09 exact-balance float residue | 1 | 2 | 0 |
| GT-10 no upper bound on amount | 1 | 0 | 1 |

The six defects a spec reader finds first are found by every model, every time. The
difference is at the edge: Opus tries a self-transfer in 3 runs of 5, Haiku in none —
the system prompt names "self-reference" among edge cases, and Haiku does not act on it.

## Reading

- **Haiku stays the default** (ROADMAP principle 5). Sonnet buys no median at 12× the
  cost. Opus buys +1 median at 23×, almost entirely GT-08 — a single scenario idea.
- Five runs a side is the ROADMAP's matrix size, not a comparison: claiming Opus is
  better needs n ≥ 10 per arm (principle 2), ~$1.8 more.
- The cheaper lever is the gap itself: a scenario idea Haiku misses (self-reference) is
  a prompt or few-shot change measured on Haiku, not a 23× model. It must stay generic —
  the generator never sees the defect list (ADR 0007).
- `--scenario-model claude-opus-5-5` is available for runs where depth matters more than
  cost (a release gate, a new target).
