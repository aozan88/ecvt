# ADR 0033 — A schema change is read by code from DDL or Alembic migrations, no model and no dependency

**Status:** Accepted (owner, 2026-12-08: c6 read from SQL and Alembic gives the same record; G6-1a/1b PASS)
**Date:** 2026-12-03
**Context:** M6-T1 turns a DB schema change into a typed change record. ADR 0027 sent
"M6's schema, decision and integration documents" down the LLM path. A migration,
though, is not prose. `ALTER TABLE … ADD COLUMN fee NUMERIC NOT NULL` states its
change as exactly as an OpenAPI diff does. Selection is scored without a judge and
must repeat (ADR 0026, 0029), so a model reading it would add variance where the text
already decides. Schema-reading libraries (sqlglot; Graphify's `SQLAdapter`, which
M6-T1a evaluates) would be a dependency for a reader the benchmark can cover with a
small parser. Real projects keep a schema as a snapshot (`schema.sql`), as a history of
SQL migrations, or as ORM migrations, and Alembic is the Python one.

**Decision:** `ecvt/adapters/sql.py`: files are read into one small set of operations
and applied in order to an empty schema. There is no database and no new dependency.
- **Inputs:** DDL (`.sql`, Postgres-style) and Alembic migrations (`.py`, `upgrade()`
  read with `ast`, never imported or run; `op.execute("…")` read as SQL).
- **Model:** tables, columns (type, NOT NULL, DEFAULT), and PRIMARY KEY, UNIQUE (also
  unique indexes), FOREIGN KEY and CHECK constraints, plus table and column renames.
  Types compare by meaning (`DECIMAL(12, 2)` = `NUMERIC(12,2)`).
- **Change folder:** `schema: {before, after | migration}`. Each value is a path or a
  list. `migration` is applied to the before state, and only then is a rename one item.
- **Record:** `kind: schema`. Items are `added` / `removed` / `renamed` / `type` /
  `required` / `default` / `primary_key` / `unique` / `reference` / `check`. Each
  element names the node as it was before the change (an added one, as it is now):
  `entity:db.<table>`, `attribute:db.<table>.<column>`.
- **Not modelled:** data statements, views, triggers, partial or expression indexes,
  other dialects' syntax, and statements naming what the state lacks. Each becomes an
  `unsupported` item with its text and `file:line`. Non-unique indexes and transaction
  control change no behaviour and make no item.
- **Graph:** `build_graph(schema=…)` and `ecvt graph --schema` add the tables. A
  foreign key is a column attribute, not an edge.

ADR 0027's LLM path stays for decision and integration documents (M6-T2) and for a
schema change's prose.

**Consequences:** the same change read from SQL and from Alembic gives the same
record (tested). Nothing links a table to the contract yet, so the impact walk reaches
no scenario and the rule router asks a person (`ask_human`). The inferred
`reads`/`writes` link from operations to columns is M6-T3's work, measured on its
benchmark changes. The parser misses dialect features: `unsupported` counts how often.

**Alternatives Considered:**
- The model reads the migration (ADR 0027 as written): rejected. It is non-deterministic
  where the text decides.
- sqlglot or Graphify as a required dependency: rejected for v1. M6-T1a may make
  Graphify an optional extra that emits the same record.
- Run the migrations in SQLite and introspect: rejected. SQLite lacks `ALTER COLUMN`
  and Postgres types, and Alembic files would have to be executed.
