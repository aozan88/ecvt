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
- **`send_to_model` is per source.** What it means on the wire is M8-T3 (egress + redaction).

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
