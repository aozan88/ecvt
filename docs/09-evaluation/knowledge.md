# Knowledge — do a09's hints help selection? (M7-T2)

> Measured 2026-12-09 on `main` after #139 (`artifacts/change-m7c/`, gitignored).
> Wallet-api only. Every result is **on these 8 changes** and says nothing beyond
> them. The IKYS section is M7-D (2026-12-10), **on those 7 changes**.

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

<!-- reproduce: python scripts/reproduce.py ikys-knowledge -->

M7-D, 2026-12-10. IKYS's scenarios are not run, so it has no a07 replay. Knowledge learns
from what older changes' fix commits reach instead ([ADR 0044](../11-decisions/0044-ikys-knowledge-learns-from-fix-reach.md),
**Rejected** after this measurement). Aggregate rates only.
- **Split by commit date**: the older 4 changes are train, the newer 3 test. A test change
  learns only from train changes, and from their fix commits, dated before it.
- **Truth is not read** by learning. It only scores.
- **Paired on / off** over the same answers: the M7-D model run, n = 10
  ([hybrid-selection](hybrid-selection.md) § IKYS). $0.
- Scored on the 3 test changes only, so "off" is not the 7-change model row.

| hints | n changes (train / test) | runs | selection P | selection R | hinted / run | hint precision | hintable |
|---|---|---|---|---|---|---|---|
| off | 4 / 3 | 10 | 0.571 (0.5–0.667) | 0.5 (0.375–0.5) | – | – | – |
| on | 4 / 3 | 10 | 0.444 (0.429–0.5) | 0.5 (0.375–0.5) | 1 (1–4) | 0.067 (1 of 15) | 6 (6–6) |

- **n = 10.** The hints fired 15 times, all on one of the three test changes. One was
  right. Recall rose in 1 of 10 runs (0.375 to 0.5). Every run had a hint, and
  precision fell in every run.
- **Why the hints are wrong.** The fix commits' reach is nearly the train changes' whole
  reach. What a test change learns from counts 88–91 % of the reached scenarios as
  changed (29 of 33, 40 of 44). A signature then says "this link changes" almost
  always. It no longer tells links apart, and it undoes the model's correct `untouched`.
- **Not an argument for the thresholds.** Six signatures could hint in every run, so the
  threshold did not block them. The source carries no signal. ADR 0041's thresholds stay
  as they are, and IKYS gets no hints from this source.
- **Bias.** The labels were confirmed from the same fix reach. That makes this hint
  precision an upper bound, and it is still 0.067.
