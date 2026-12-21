# Second real repository — aggregate rates (M8-T12, ADR 0054)

> **Status: pending.** This page is a skeleton until the owner's measurement session
> fills it, and gate G8-12b fails while this line is here. Only aggregate rates enter
> this repository (`real-repo-rates.json`, ADR 0032, 0038). The commit list, labels,
> `ecvt.yaml` and outputs stay in the session's working folder, outside both
> repositories.

## Method

- **Repository.** <one line: stack, number of services, test framework; no names>.
  The checkout is read; nothing is written to it. `ecvt.yaml` lives in the working
  folder and points at the checkout.
- **Contract.** <versioned with the code / one export, fixed for every change, so contract
  diffs are not seen>.
- **Setup, as a new user.**
  - `ecvt init` gives: <sources found>.
  - `ecvt doctor`: <PASS / WARN / FAIL counts>; a database user that can write stops it.
  - Time from install to first graph: <minutes>.
- **Changes.** <n ≥ 5> real commits, chosen by ADR 0054's rule before any run: the
  newest that touch a contract, code, settings or schema of a service with tests.
  Merges and pure renames are skipped, and no change is dropped after a run.
  - By kind: <api / code / config / schema / decision>.
- **Truth** (ADR 0054). The unit is the repository's existing tests.
  - Method A, co-changed tests: <k> changes.
  - Method B, blind owner labels: <m> changes, with label hashes written before the
    first run.
- **Turkish document source.** <used: which kind, sanitised per ADR 0038 / not used>.
- **Arms.**
  - walk: 1 run, $0;
  - ECVT (impact + model): n = 10, the model's link step plus a02's test links;
  - hybrid is not an arm here: it only filters scenarios, which are not scored.

  Prediction: the test files of the impact's `tests.affected`, over the change's
  contract / settings / schema diff and the C# methods it changes. Unit: the test file.

## Result

<!-- reproduce: python scripts/reproduce.py real-repo -->

Pooled over the changes, test-file level. The model rows are min / median / max over n = 10.

| arm | n changes | runs | precision (min / median / max) | recall (min / median / max) | coverage gap | cost |
|---|---|---|---|---|---|---|
| walk | — | 1 | — | — | — | $0 |
| ECVT (impact + model) | — | 10 | — / — / — | — / — / — | — | — |

By truth method (median over runs):

| arm | A: precision | A: recall | B: precision | B: recall |
|---|---|---|---|---|
| walk | — | — | — | — |
| ECVT (impact + model) | — | — | — | — |

## Findings

- <what the walk's precision says, now that recall is not 1.0 by construction>
- <where the model loses recall, by change kind, without naming the change>
- <coverage gap: changed code no test links>
- Method A undercounts what a change breaks (ADR 0054), so precision is a lower bound.

## Limits

- <n> changes from one repository: the rates describe these changes, not the tool in
  general.
- Tests are not run, so no catch rate (ADR 0048 is the route to it in M9).
