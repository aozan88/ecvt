# Flags, scheduled jobs, views and procedures (M8-T9)

A project's behaviour does not live only in its API contract. Feature flags switch
code paths, scheduled jobs run without a request, and stored procedures and views hold
business logic in the database. ECVT reads all four into the graph by code ($0, no
model), so a change to them shows up in `ecvt impact` like any other change.

| Source | Becomes | Read from |
|---|---|---|
| Feature flags | `config_key:flag.<name>` (`kind: flag`) | flagd / OpenFeature JSON or YAML (`state`, `variants`, `defaultVariant`), or a plain `flags:` / `features:` mapping |
| Scheduled jobs | `config_key:cron.<name>` (`kind: cron`) | a crontab, Kubernetes `kind: CronJob` YAML, or a `schedules:` / `jobs:` mapping |
| Views | `view:db.<name>` | `CREATE [OR REPLACE] [MATERIALIZED] VIEW` in the schema files |
| Procedures, functions, triggers | `procedure:db.<name>` (`kind: procedure / function / trigger`) | `CREATE [OR REPLACE] PROCEDURE / FUNCTION / TRIGGER` |

A crontab job is named by a `# name: <job>` comment on the line above it, otherwise by
its command. Two definitions of one name are both kept (`report`, `report_2`).

## Commands

    ecvt graph --flags flags.yaml --schedules deploy/cronjobs.yaml crontab
    ecvt graph --schema db/schema.sql      # views and routines come with the tables

Or name them on the repo source in `ecvt.yaml`, and `ecvt graph --sources` reads them.
A db source's `objects` list limits which of views, procedures and triggers are read:

```yaml
  - {id: app, type: repo, path: ., contract: openapi.json, flags: [flags.yaml], schedules: [crontab]}
  - {id: db, type: db, schema_files: [db/schema.sql], objects: [tables, columns, views]}
```

A change folder can diff them too: `flags: {before: …, after: …}` and
`schedules: {before: …, after: …}` in `change.yaml` give `config` items (`added`,
`removed`, `value`). A schema change gives `added`, `removed` or `changed` for a view or
procedure. Its text is compared with case and spacing folded, so reformatting is not a
change.

## What a body reads and writes

The body is read by code. A procedure is never run, and no row is read (ADR 0045):

- **writes:** `INSERT INTO`, `UPDATE`, `DELETE FROM`, `MERGE INTO`, `TRUNCATE`, `REPLACE INTO`;
- **reads:** `FROM`, `JOIN`, `USING`. A trigger also reads its `ON` table;
- **calls:** `CALL`, `EXEC`, `PERFORM`, or `name(` of another known routine.

Only names the schema knows become edges. An alias, a CTE or a temporary table is not a
table, and text in single quotes (dynamic SQL) is not read. Each edge is `explicit`,
with the routine as its evidence. When a procedure changes, the impact walk also starts
at the tables it writes, so the operations on those tables, and their scenarios, are
reached.

The end of a routine is found per dialect: PostgreSQL dollar quotes, SQL Server `GO`
batches, MySQL `DELIMITER`, Oracle `BEGIN … END;` with a declare section and a `/` line.

## knowledge.json is pinned to the graph schema

a09's signatures are edge types along a walk, so a new node or edge type changes them.
`ecvt knowledge` now records `graph_schema`, read from each flow's `graph.json`.

- Flows walked on different graph schemas are refused.
- A flow with no `graph.json` is listed under `unpinned`.
- `ecvt impact --knowledge` refuses a file learned on another graph schema, or on an
  unrecorded one, and says how to rebuild it: `ecvt knowledge <change flows> -o <file>`.

For a private target, keep the file outside the repository. Name the path in
`ecvt-settings.local.yaml`:

```yaml
knowledge:
  path: ~/private/acme/knowledge.json
```

`ecvt knowledge` then writes there, and `ecvt impact --knowledge` (with no path) reads
from there. A path inside the repository is refused.
