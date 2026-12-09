# Knowledge — do a09's hints help selection? (M7-T2)

> Measured 2026-12-09 on `main` after #139 (`artifacts/change-m7c/`, gitignored).
> Wallet-api only. Every result is **on these 8 changes** and says nothing beyond
> them. The IKYS section is pending.

<!-- reproduce: python scripts/reproduce.py knowledge -->

## Question

ECVT's model labels a scenario `untouched`. Do past changes show that scenarios like
it did change, often enough to send it back to `rerun`? And are those hints right
(ADR 0041)?

## Method

- **Signature** (a09, code only): `change kind | item changes | path edge types |
  expectation`. Each change's frozen scenarios are replayed on the system before and
  after the change. a07's diff says which scenarios changed. Knowledge learns from those
  replays, never from `truth.yaml`.
- **Thresholds**: a signature hints only when it was seen at least 3 times, in at least
  2 other changes, and changed in at least half of them.
- **Leave-one-change-out**: the change being mapped is never in what its hints were
  learned from.
- **Paired on / off over the same model output.**
  - "Off" is the ECVT arm's answer. "On" is the same answer after `apply_hints`, which
    can only move `untouched` to `rerun`.
  - Hinting costs $0. Each run learns from its own ECVT answers.
- **Hint precision**: the share of hinted scenarios the truth selects. **`hintable`**:
  signatures that could hint at all.
- The ECVT answers are M7-B's 10 runs, copied into `artifacts/change-m7c/` (see
  `hybrid-selection.md`).

<!-- python scripts/knowledge_benchmark.py all --set all --out artifacts/change-m7c -->

## Wallet (n = 10)

| hints | n | selection P | selection R | hinted / run | hint precision | hintable |
|---|---|---|---|---|---|---|
| off | 10 | 0.600 (0.5–0.673) | 0.890 (0.829–0.951) | – | – | – |
| on | 10 | 0.600 (0.5–0.673) | 0.890 (0.829–0.951) | 0 (0–0) | – (no hints) | 0 (0–0) |

- **n = 10** (M7-B: 8). #139 keeps a change that failed at ingestion. Runs 4 and 6,
  where ECVT's c7 failed, now count with seven changes and 21 signatures. The other
  runs have 26.
- Recall was higher with hints in 0 of 10 runs. Hint precision is undefined because
  nothing was hinted.
- The replays changed these numbers of scenarios (out of 28 per change): c1 0, c2 5
  (one newly failing), c3 18, c4 2, c5 2, c6 7, c7 2, c8 1. The counts are the same
  as M7-B's.

### Why the wallet gives 0 hints

The count is 0 by construction, not as a finding:
- A signature starts with the change kind.
- With leave-one-change-out, a hint needs two *other* changes of the same kind.
- The wallet's eight changes have at most two of a kind (c1–c2 api, c3–c4 config).

So no signature can reach the threshold, and `hintable` is 0 in every run. The wallet
tests the plumbing (learn, apply, paired report, $0). It cannot test whether hints
help.

## IKYS (time-ordered)

Pending (IKYS measurement). A real system has enough changes of one kind for a
signature to hint. On IKYS the measurement must be **time-ordered**: a change is hinted
only from changes made before it, never from later ones. The rows will be aggregate
rates only.

| hints | n changes | selection P | selection R | hinted / run | hint precision |
|---|---|---|---|---|---|
| off | pending (IKYS measurement) | | | | |
| on | pending (IKYS measurement) | | | | |
