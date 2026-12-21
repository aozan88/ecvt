# Second real repository: aggregate rates (M8-T12, ADR 0054)

> Measured by the owner on a private checkout, outside both repositories. Only aggregate
> rates enter this repository (`real-repo-rates.json`, ADR 0032, 0038). The commit list,
> `ecvt.yaml` and outputs stay in the session's working folder; the repository, its
> commits, files and classes are not named here.

## Method

- **Repository.** A modular .NET backend: 47 projects (36 modules, 11 test projects),
  xUnit, controllers with route attributes. The checkout is read and nothing is written
  to it (`git status --porcelain` was empty after every round). Its React frontend tests
  are not read (test adapter: pytest, xUnit, Postman; the frontend adapter is M9).
- **Contract.** No OpenAPI file is versioned. One export from the service run without a
  database (OpenAPI 3.1.1, 364 operations) is fixed for every change, so contract diffs
  are not seen.
- **Setup, as a new user** (Windows, Python 3.14).
  - `ecvt init` found the target only. The contract lives outside the checkout, so
    `init` wrote no repo source; it and its tests folder were added by hand. The
    database was not added: its schema is EF Core migrations (C#), which ECVT does not read.
  - `ecvt doctor`: 7 PASS, 0 WARN, 1 FAIL (the target URL: the service was not running).
  - Time from install to first graph: about 15 minutes.
  - The graph holds the 224 xUnit tests of the tests folder; 82 link to an operation by code.
- **Changes.** 5 real commits, chosen by ADR 0054's rule before any run (the newest
  non-merge commits touching the contract, settings, schema or code; pure renames
  skipped; none dropped after a run). All 5 are code changes.
- **Truth** (ADR 0054). The unit is the repository's existing tests, scored per test file.
  - Method A, co-changed tests: 3 changes.
  - Method B, blind owner labels: 0. The other 2 changes have no truth and are not scored.
- **Turkish document source.** Not used.
- **Arms.**
  - walk: 1 run, $0;
  - ECVT (impact + model): n = 10, the model's link step plus a02's test links;
  - hybrid is not an arm here: it only filters scenarios, which are not scored.
- **Rounds, on the same locked truth** (`real_repo.py --round`). Two fixes were made
  **after seeing the first result**, so rounds 2 and 3 are not blind. Both are general
  defects reproduced on synthetic tests, not settings fitted to these 5 changes:
  1. *first*: the released code;
  2. *after-fix* (#171): C# 12 primary-constructor types were read as one method, so
     the methods inside them were lost;
  3. *a02-fix* (#172): a02's failures are recorded by kind, and one bad link no longer
     fails its whole batch.

## Result

<!-- reproduce: python scripts/reproduce.py real-repo -->

Pooled over the 3 scored changes, test-file level. The model arm's n = 10 runs gave
identical rates, so min = median = max in every round.

| round | arm | runs | precision (min / median / max) | recall (min / median / max) | coverage gap | cost |
|---|---|---|---|---|---|---|
| first | walk | 1 | — (nothing predicted) | 0 | 1.0 | $0 |
| first | ECVT (impact + model) | 10 | — / — / — | 0 / 0 / 0 | 1.0 | $0.527 |
| after-fix | walk | 1 | 0.022 | 0.667 | 0.823 | $0 |
| after-fix | ECVT (impact + model) | 10 | 0.022 / 0.022 / 0.022 | 0.667 / 0.667 / 0.667 | 0.823 | $0.527 |
| a02-fix | walk | 1 | 0.022 | 0.667 | 0.823 | $0 |
| a02-fix | ECVT (impact + model) | 10 | 0.022 / 0.022 / 0.022 | 0.667 / 0.667 / 0.667 | 0.823 | $0.527 |

By truth method: all scored changes are method A, so A equals the pooled row; B has no
changes. The share of tests with no link was 0.651 in every row. a02 failed in all 50
model predictions of each round: no kind recorded (first), `other` (after-fix, re-scored),
`cut_off` (a02-fix). Total spend over the three rounds: about $1.58.

## Findings

- **The first zero was ECVT's, not the repository's.** Controllers were read; most
  services were not: about 115 of 861 declared service methods, so 63 of 327 controller →
  service calls resolved. After #171: 503 of 861 and 327 of 327; changed methods reached
  from an operation went from 3 of 58 to 43 of 70, and from a test from 0 to 35.
- **Precision 0.022: calls are resolved by name.** `service.ListAsync(` links to every
  `ListAsync`; 354 controller methods have 5531 `calls` edges, 1333 of 1711 code nodes are
  reached from an operation, and about 30 test files are predicted per change. Resolving
  by the receiver's declared type is the fix (M9).
- **Recall stops at 2/3.** One change's 7 true tests are unit tests that send no request;
  110 of the 142 unlinked tests are like them. They can only be reached by a test → code
  link, which neither the adapter nor a02 (targets: operations, entities, rules) writes (M9).
- **The model arm never contributed here.** a02 asks about at most 40 of ~140 waiting
  tests, and its answer was cut off every time (2000 tokens, doubled once to 4000). Smaller
  batches, a larger budget or shorter quotes are the options (M9); the model's link step
  added nothing either. ECVT (impact + model) therefore equals the walk in every round.
- **Setup gaps:** `init` writes no repo source when the contract is outside the
  repository; EF Core migrations are not read as a schema.
- Method A undercounts what a change breaks (ADR 0054), so precision is a lower bound.

## Limits

- 5 changes, 3 scored, all code, from one repository: the rates describe these changes,
  not the tool in general. No change exercised the contract, settings or schema paths.
- Rounds 2 and 3 followed the first result (above). No further round was run: fixing
  precision or a02 now would fit the tool to these 5 changes.
- The model arm is not measured in effect, only in cost: it failed before adding a link.
- Tests are not run, so no catch rate (ADR 0048 is the route to it in M9).
