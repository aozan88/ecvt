# ADR 0045 — One access layer: `ecvt.yaml` `sources:` names what ECVT may read, and how

**Status:** Accepted (2026-12-21, by the owner, #PRNUM; M8-T1 / T2 / T3 built and tested)
**Date:** 2026-12-11
**Context:** Until v2.0.0 ECVT read one target it owned: the wallet-api example, whose
contract, config and documents sit in this repository, and IKYS, read in a private
session (ADR 0038). Beta (Master Plan v8) connects ECVT to someone else's system: its
repo, documents, DB schema, integrations and API. Each command today takes its inputs
as paths and flags (`ecvt change`, `ecvt graph --schema --docs`, `--base-url`), so
nothing states in one place what ECVT may read, with which credential, and what of it
may reach a model provider. A reviewer at the target's company asks exactly that.

**Decision (proposed):**
- **`ecvt.yaml` at the target project's root is the project config.** It is separate
  from `ecvt-settings.yaml` (the ECVT owner's spend switches, ADR 0031).
- **`sources:` is a list; every input is one entry.** Fields: `id`, `type`
  (`repo`, `docs`, `db`, `integration`, `target`), location (path, URL or DSN env name),
  `credential_env` (the *name* of an env var or secret, never a value), `send_to_model`
  (`false` | `redacted` | `true`, default `false`), `owner`.
- **`db` reads the schema only:** tables, columns, constraints, stored procedures, views,
  triggers. Row reading is off by default and needs `rows: true` on the entry.
- **`target`** carries the API's auth: API key, OAuth2 client credentials, or one test
  user per role, each as env names. An `environment` (`dev` | `staging` | `prod`) rides on it
  (M8-T4).
- **Commands read sources by id.** Adapters receive what the access layer opened; no
  adapter opens a path, URL or DSN by itself.
- **Credentials never enter config, logs, audit or reports.** A config that contains a
  value where an env name belongs is rejected by `ecvt doctor`.
- **`ecvt doctor` checks every source** (reachable, least privilege). It stops when the DB
  user can write.

**Consequences:** One file answers "what does ECVT read here, and what leaves". Every
existing flag keeps working as a one-entry implicit config for the wallet example, so
the PR workflow and reproduce figures do not move. Each new adapter (M8-T8 tests, M8-T9
flags / cron, M10 AsyncAPI) is a new `type`, not a new flag. The cost: a schema to
version, and one more file for a first-time user (`ecvt init` writes it).

**Alternatives Considered:**
- Keep flags per command: rejected. No single place to review access or egress.
- Credentials in the config with file permissions: rejected. Configs get committed.
- One `send_to_model` switch for the whole run: rejected. Code and docs differ in risk.
- Put sources in `ecvt-settings.yaml`: rejected. That file is the ECVT owner's, not the
  target project's.
