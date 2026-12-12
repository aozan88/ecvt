# `ecvt.yaml` — the access layer

ECVT reads someone else's system only through the sources listed in `ecvt.yaml` at that
project's root (ADR 0045, M8-T1). This file says what ECVT may read, with which
credential, and what may reach a model provider. Example:
[`examples/wallet-api/ecvt.yaml`](../examples/wallet-api/ecvt.yaml).

```yaml
version: 1
project: billing
sources:
  - id: code
    type: repo
    path: ../billing          # or url: https://… with credential_env: REPO_TOKEN
    contract: openapi.json
    config: [appsettings.yaml]
    send_to_model: redacted   # false (default) | redacted | true
    owner: billing-team
  - id: decisions
    type: docs
    path: ../billing/docs/adr # or url:
    kind: decision            # decision | integration
  - id: store
    type: db
    dsn_env: BILLING_DB_DSN   # live: schema only (tables … triggers); or schema_files: [...]
    rows: false               # default; rows never go to a model unredacted
  - id: payments
    type: integration
    url: https://payments.example.org/openapi.json
    kind: openapi             # openapi | webhook
  - id: staging
    type: target
    base_url_env: BILLING_STAGING_URL   # or base_url: https://…
    environment: staging      # dev | staging | prod — required, never defaulted
    auth:
      type: role_users        # none | api_key | oauth2_client_credentials | role_users
      users:
        clerk:   {username_env: CLERK_USER,   password_env: CLERK_PASS}
        manager: {username_env: MANAGER_USER, password_env: MANAGER_PASS}
```

| Auth | Fields (all `*_env` are env var names) |
|---|---|
| `api_key` | `key_env`, `header` (default `X-API-Key`) |
| `oauth2_client_credentials` | `token_url`, `client_id_env`, `client_secret_env`, `scope` |
| `role_users` | `users: {<role>: {username_env, password_env}}` |

## Rules

- **No credential in the file.** Every credential field ends in `_env` and names an
  environment variable (or a CI secret mapped to one). The loader refuses a value
  that looks like a secret anywhere in the file (a password in a URL, an API key,
  a token, a private key) and names the field, never the value.
- **Unknown fields are errors**, so a typo cannot silently widen access.
- **Paths are relative to `ecvt.yaml`'s folder.**
- **`send_to_model` is per source.** On the wire: see *Egress* below (M8-T3).

## Commands

```bash
ecvt sources [ecvt.yaml] [--json]           # what may be read; env names and set / NOT SET
ecvt graph --sources ecvt.yaml -o graph.json # the graph from the sources, no flags
```

`ecvt graph --sources examples/wallet-api/ecvt.yaml` writes the same bytes as
`ecvt graph --target examples/wallet-api --schema examples/wallet-api/schema.sql`.
The flags keep working.

## `ecvt init` and `ecvt doctor` (M8-T2)

```bash
ecvt init [folder] [--force]        # writes ecvt.yaml from file names; keeps an existing one
ecvt doctor [ecvt.yaml] [--offline] [--json]
```

`init` finds an OpenAPI contract (`openapi.*` / `swagger.*`, three levels down), the
service config beside it, DDL / Alembic migrations and `docs/adr`-style folders. It writes
every source with `send_to_model: false` and a target with `base_url_env` and
`environment: dev`.

`doctor` prints one line per check: PASS, WARN, SKIP, FAIL or STOP.

| Source | Checked |
|---|---|
| repo | the folder, the contract parses (paths, operations), config files exist |
| docs | files match the glob |
| db | schema files parse. A live DSN: connect, then read privileges from the catalog. **STOP (exit 3) if the user can insert / update / delete, run DDL or owns the database.** Postgres `pg_roles` / `has_table_privilege` / `has_schema_privilege`; MySQL `SHOW GRANTS`; SQL Server `fn_my_permissions` + `sysadmin`; SQLite a same-value write, rolled back (`?mode=ro` passes) |
| integration | a file parses; a URL answers (401 / 403 is a warning) |
| target | credentials set, the base URL answers, OAuth2 issues a token; `prod` is a warning |

`--offline` touches no network or database. Exit codes:

- 0: PASS, WARN or SKIP only;
- 1: a FAIL;
- 3: a STOP.

Doctor never prints a DSN or credential value. Drivers are extras: `pip install
'ecvt[db-postgres]'`, `db-mysql` or `db-mssql`. For SQL Server, give an ODBC
connection string.

## Egress: what leaves for the model (M8-T3)

Every model request goes through one function, which applies the strictest
`send_to_model` among the target's `repo`, `docs`, `db` and `integration` sources:

| Setting | The request |
|---|---|
| `false` | refused before a client exists; the command says to use `--no-model` |
| `redacted` | sent after redaction: credentials, e-mail, Turkish mobile numbers, T.C. kimlik no, IBAN, card numbers, IPv4 |
| `true` | sent as is |

`--no-model` refuses every request, with `--knowledge` on too (tested at the socket
level). Each request sent adds one line to `egress.jsonl` beside the command's output:
call, model, attempt, bytes, sha256, source ids, policy, redaction counts — never text.

Auth headers, tokens, keys and URL secrets are masked in everything ECVT writes:
`executions.jsonl` and the reports (`.md`, `.html`, `impact-report.json`).

## Run safety (M8-T4)

`ecvt run` checks every request before it leaves:

| Check | Source | Default |
|---|---|---|
| environment | target `environment`, or `--environment` (cannot loosen `prod`) | dev |
| methods | `prod`: GET / HEAD / OPTIONS only; `--allow-prod-writes "<reason>"` lifts it and writes the reason to the run's `audit.jsonl` | any outside prod |
| hosts | `--base-url` must be the target's host or in its `allowed_hosts`; loopback names count as one | the base URL's host |
| rate | target `rate_limit_per_s`, or `--rate-limit` | dev none · staging 20/s · prod 5/s |
| kill switch | `--kill-file`, `ECVT_KILL_FILE` | `<out-dir>/STOP` |

While the kill file exists, nothing is sent and the remaining scenarios are recorded
as `stopped`. A refused request is recorded with `error_type: refused`.

What a run creates, how it is named and that it is gone at the end: `setup/test-data.md` (M8-T5).

## Audit (M8-T7, ADR 0046)

Each `ecvt run` appends to `audit.jsonl` in its run folder (`<out-dir>/`, or
`runs/<run_id>/` with `--manager`): who started it (`cli`, `page`, `pr`, `ci`, `watcher`)
and the `ecvt.yaml` hash, each source's hash, a pointer to each `egress.jsonl` line, each
decision with its evidence line and label (`rule`, `model`, ...), each output's hash, one
`cost` line per model call. Hashes, ids and pointers only; every line holds the previous
line's hash, so an edit shows. `run.json` gets `model_usage` per model (failed attempts and
abandoned stage threads included); M8-T10's budget cap reads its `cost_usd`.

    ecvt audit show artifacts/runs/<run>              # verify the chain, list the events
    ecvt audit export artifacts --since 2026-12-01 --format csv -o audit.csv

`export` refuses a broken chain. `audit: {retention_days: 90}` in `ecvt.yaml` removes whole
audit files older than that at the next run, and that run's audit records the removal.
