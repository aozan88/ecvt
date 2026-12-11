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

Next: `ecvt init` writes this file and `ecvt doctor` checks it (M8-T2). Doctor stops when
the DB user can write.
