# Change benchmark v1 — wallet-api (M5-T1, ADR 0026)

Five changes to the demo wallet API, each with the answer ECVT should give:
which existing scenarios the change breaks, which must be re-run, and which new
edge cases it calls for. The labels were written from each change's document
alone, before any run, and are **never given to an agent** (principle 3).

| Change | Kind | What changes | Invalidated | Rerun | Ambiguous | New | Bug it brings |
|---|---|---|---|---|---|---|---|
| `c1-idempotency-key` | API | optional `idempotency_key` on `POST /transfers` | 2 | 0 | 0 | 5 | reused key, other body → 200 |
| `c2-history-endpoint` | API | history moves to `GET /transactions?account_id=` | 5 | 0 | 0 | 4 | unknown account → 200 `[]` |
| `c3-transfer-fee` | config | `transfer_fee_pct` 0 → 1.5 | 13 | 5 | 2 | 5 | fee truncated, no minimum |
| `c4-daily-limit` | config | `daily_transfer_limit` none → 500 | 0 | 2 | 0 | 6 | limit ignores the current amount |
| `c5-no-self-transfer` | business rule | self-transfers refused (resolves GT-08) | 0 | 2 | 0 | 3 | refused transfer still in history |

## The scenario set

`../scenarios/frozen-v1.jsonl`: 28 scenarios, ids `fz-01`–`fz-28`, copied unchanged
(ids aside) from two recorded, judge-graded runs: `fz-01`–`fz-14` from the M4-T6
baseline's first ECVT run, `fz-15`–`fz-28` from gate G4's fourth chain run. It stands
for "the tests we already have". It is frozen: labels refer to it, and a07 will
replay it (ADR 0017). `ecvt run --scenarios examples/wallet-api/scenarios/frozen-v1.jsonl`
runs it.

## Files per change

- `change.yaml` — **the input**: `kind` (`api`, `config`, `business_rule`), the change
  `document` as it would be communicated (release note, operations notice, decision
  record), the `contract` or `config` before and after, and how to `run` the system
  after the change.
- `truth.yaml` — **the answer**, read only by scoring code.

`ecvt change <folder>` diffs what `change.yaml` names into a typed change record
(M5-T3, ADR 0027): the input the impact mapper starts from.
- `app.py` (API and rule changes) — the API after the change. Config changes use the
  main `app.py` with the `config.yaml` here (`WALLET_CONFIG=<file>`).
- `openapi.json` (API changes) — the contract after the change, generated from `app.py`.

## Classes

Each scenario of the frozen set gets one class per change; a scenario a `truth.yaml`
does not list is **untouched**.

- **invalidated** — as written, it can no longer test what it states: a request it sends
  or an expectation it states contradicts the changed contract (a removed path, an exact
  balance a fee now changes, a deduplication the contract no longer promises).
- **rerun** — still valid as written, but the change document alters what the system does
  for the requests it sends, so its observations can differ.
- **untouched** — the change document alters nothing it sends or states. A scenario that
  only calls a changed operation with requests the change leaves alone is untouched:
  replaying everything after every change is a07's job (tier 1, ADR 0025), not selection.
- **ambiguous** — the document does not decide; excluded from precision and recall and
  reported apart (decision 5 of 2 Dec).
- **new** — edge cases the change calls for that no frozen scenario covers. Matched to a
  run's new scenarios by the judge (M5-T7); `reveals` names the change's bug a new case
  would expose.

Labels come from the change document and the contract diff only, never from reading the
after-version code. Each label carries its reason.

## Introduced bugs

Each change ships one defect in its after-version (`bugs` in `truth.yaml`; code
comments `change bug cN-b1`). The config changes' defects live in the main `app.py`
behind `transfer_fee_pct` and `daily_transfer_limit`, inactive at the defaults in
`../config.yaml`, so the static benchmark (`../ground_truth.yaml`) is unchanged.
`tests/test_change_benchmark.py` shows each one, and the specified behaviour around it.

## Routes

The Manager's change router (M5-T4a) is scored against the route each `truth.yaml`
implies, by `scripts/route_benchmark.py`: `ask_human` when the change leaves scenarios
`ambiguous`; otherwise `generate_delta` when it invalidates any or calls for `new`
cases; otherwise `rerun_only`. On v1 that is c3 → `ask_human`, the other four →
`generate_delta`.
