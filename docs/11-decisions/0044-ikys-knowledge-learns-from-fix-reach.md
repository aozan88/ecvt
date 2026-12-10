# ADR 0044 — On IKYS, Knowledge learns from what older changes' fix commits reach

**Status:** Rejected (2026-12-10, M7-D: measured time-ordered, 4 train / 3 test, n = 10.
Hints fired 15 times and 1 was right (hint precision 0.067). Selection P fell from 0.571
to 0.444 and recall stayed 0.5; recall rose in 1 of 10 runs. The fix reach marks 88–91 %
of the reached train scenarios as changed, so a signature cannot tell links apart. IKYS
gets no hints from this source; `--knowledge` stays as the tool that measured it)
**Date:** 2026-12-10
**Context:** ADR 0041 has a09 learn from a07's replays: the scenarios a change's
replay changed. IKYS's scenarios are not run (ADR 0038: no host, no database), so it
has no replay and a09 has nothing to learn from there. M7-T2 still asks for an IKYS
measurement that is **time-ordered**: a change is hinted only from changes made
before it. The manifest records, for each change, the later commits that fixed what
it broke. `private_replay.py --suggest` already walks the domain graph from the
methods those fixes changed, which gives the scenarios the fixes reach. That set is
a real observation of the code's history, and computing it does not read the truth.

**Decision:**
- **Learning source** (IKYS only): for a train change, the "seen" scenarios are the
  ones its impact reached (with a walk path), as in ADR 0041. The "changed" ones are
  those its fix commits reach in the graph just after the change (the `--suggest`
  walk). The truth is never read. ADR 0041's signature, thresholds (≥ 3 seen, ≥ 2
  changes, ≥ 50 % changed) and raise-only rule are unchanged.
- **Split**: changes are sorted by commit date. The older half, rounded up, is train
  and the rest is test. Seven changes give 4 train and 3 test.
- **No future**: a test change learns only from train changes made before it, and
  only from their fix commits dated before it. A fix that came later was not known
  at the time.
- **Paired**: hints are applied to the test changes' answers from a model run
  (`--knowledge <replay folder>`, $0). Off and on use the same model output.
- **Output** (`--rates`, outside the repo): only `n_train`, `n_test`, `runs`, `off`,
  `on`, `hint_precision` and `cost_usd`. Gate G7-2c reads it.

**Consequences:** IKYS's truth was labelled from the same fix-reach walk
(`labels.md`), so a train signature's "changed" count is close to what its labels
say. A hint is then right more often than it would be if the outcome were observed
independently, so hint precision here is an upper bound. With 3 test changes, the
result says only whether a hint can fire and land on these changes, not whether
hints pay in general.

**Alternatives Considered:**
- Learn from the truth labels of train changes: rejected, for the same reason as in
  ADR 0041. They are the answer key.
- Run IKYS's scenarios to get a07 replays: rejected. ADR 0038 forbids connecting.
- Leave-one-change-out over all seven, as on the wallet: rejected. It would learn
  from later changes, and the time order is the point of M7-T2.
- Rolling split (each change learns from all older ones): rejected for now. Most
  changes would have no fix-before-them history, and a fixed split is simpler to
  state.
