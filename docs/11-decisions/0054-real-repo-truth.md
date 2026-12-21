# ADR 0054 — The second real repository's truth is set before ECVT runs: co-changed tests first, blind labels second

**Status:** Accepted (2026-12-21, by the owner, #PRNUM; measured in #173: three rounds on one locked truth, fixes after the first result disclosed)
**Date:** 2026-12-12
**Context:** The IKYS replay (M6-T4, `ikys-replay.md`) drafted its truth from the
graph's reach. So the walk's recall was 1.0 by construction, and the model was scored
against labels the walk had suggested. M8-T12 measures a second real repository:
init → doctor → ≥ 5 real changes, n = 10. Master Plan v9 asks for a truth method fixed
by ADR: the owner labels without seeing ECVT's output, or the tests changed in the
same PR are the truth.

**Decision:**
- **Unit of truth: the repository's existing tests** (`test` nodes, ADR 0051). The
  prediction is the impact's `tests.affected`. Scenarios a03 writes are not scored here.
- **Method A, co-changed tests (first choice).**
  - Truth = the existing test files that the change modifies, plus its fix commits
    (`fixes`, as in M6-T4).
  - Excluded: test files added by the change, and edits that only rename or reformat
    (a whitespace-only diff).
  - Mechanical, from git, and blind by construction: no one reads ECVT's output to
    make it.
- **Method B, blind owner labels (when A is empty).**
  - Used for a change that modifies no existing test, if it has a contract,
    setting or schema side.
  - The owner labels from the diff and the test list alone.
  - The label file's sha256 is written to the run folder before the first ECVT
    call. Scoring refuses a label file whose hash differs.
- **Changes are chosen by rule, before any run.** The newest ≥ 5 commits (or PRs)
  that touch the contract, code, settings or schema of a service with tests. Merges
  and pure renames are skipped. The list and its rule go in the report. A change is
  not dropped after a run.
- **Arms and n.**
  - walk: one run, $0;
  - model: n = 10 runs, reported as min / median / max;
  - hybrid, only if the spend setting allows it.
- **Metrics.** Pooled over changes:
  - test-level precision / recall of `tests.affected`;
  - coverage gap: changed code no test links;
  - cost.

  Changes labelled by A and by B are reported apart, then together.
- **Aggregate only** (ADR 0032, 0038). This repository gets the rates and the method.
  The commit list, labels and outputs stay with the owner.

**Consequences:**
- The walk no longer wins recall by construction. Neither arm saw the truth.
- Method A undercounts: developers do not always update the tests a change breaks.
  Measured precision is a lower bound. The report says so.
- Method B depends on one person. The hash shows the labels came first. It does not
  show they are right.

**Alternatives Considered:**
- **Graph-reach labels, confirmed by the owner (M6-T4):** rejected. They make the walk
  right by construction.
- **Run the tests before and after (true failures):** rejected for M8. It needs the
  system running per commit. It is the better truth, and it is noted for M9 (flaky
  separation, ADR 0048).
- **Scenario-level truth:** rejected here. The scenarios are generated per run, so
  their truth would be relabelled per run.
