# Graphify spike — can it read ECVT's schema changes? (M6-T1a)

> 2026-12-03 · `graphifyy[sql]` 0.9.125 (Apache-2.0) in a throwaway venv, never in
> ECVT's environment · input: `tests/fixtures/schema-change/` (the M6-T1 fixture) and
> `examples/wallet-api/app.py`. Decision: ADR 0034.

## Question

M6-T1 reads a schema change into a typed record (ADR 0033): columns, types, NOT NULL,
defaults, constraints, renames, from DDL or Alembic. ROADMAP M6-T1a: could Graphify's
SQL extractor, plus a thin layer that maps its graph onto ours, do the reading instead?
And would a positive result make it M7's code adapter too?

## What Graphify gives

`graphify.extractors.sql.extract_sql(path)` uses tree-sitter-sql, with regex recovery
for routines and triggers. Each file runs locally in about 3 ms, and extraction makes
no network call. Query logging is opt-in.

| Input | Graphify | ECVT `SQLAdapter` (ADR 0033) |
|---|---|---|
| `schema.sql`: tables | `accounts`, `transfers` (with line) | same |
| columns, types | — | 9 columns, normalised types |
| NOT NULL, DEFAULT | — | yes |
| PK / UNIQUE / CHECK | — | yes (named or not) |
| foreign keys | `transfers references accounts` (table to table, twice) | `transfers.source → accounts(id)`, per column |
| indexes | index nodes, `indexes` edge | unique ones as constraints, others ignored |
| `0002_fee.sql` (ALTER TABLE ×8, CREATE/DROP INDEX, UPDATE) | an index node plus two sourceless stub nodes, `transfers` and `accounts`. Nothing about what changed | 11 typed items, 1 `unsupported` |
| Alembic `.py` | Python structure only (functions, imports) | same operations as the SQL |
| routine bodies | `apply_fee reads_from accounts`, `writes_to ledger`. It missed `UPDATE transfers` in the same body | not modelled (`unsupported`) |
| ids | from the file path (`gin_schema_accounts`), or bare (`transfers`) for stubs | `entity:db.accounts`, independent of the path |

On `app.py` (the wallet API): 11 nodes and 22 edges. These are functions, pydantic
models, `inherits` and imports, plus `create_account references post`. The route
path (`/accounts`) is lost, so a handler cannot be tied to `operation:POST /accounts`
without our own reading of the decorators. Config keys that are read (`daily_transfer_limit`)
do not appear.

## Cost of adopting it

- 189 MB venv, 35 packages: about 30 tree-sitter grammars, networkx and numpy are
  required even for the `sql` extra alone.
- 0.9.125 is one of several hundred releases. The SQL extractor was "moved verbatim
  from graphify/extract.py": its internal API moves.
- No column model to map from. A thin layer cannot add what the source graph does not hold.

## Reading

1. **Schema changes: no.** Graphify's SQL graph describes structure: which tables
   exist and which reference which. ECVT's record needs semantics: which column
   changed and how. The thin layer the ROADMAP imagined would have to re-parse the
   statements, which is what `SQLAdapter` already does.
2. **Where it could help later:** a routine's `reads_from` / `writes_to` tables, which
   is the kind of inferred link M6-T3 needs from operations to tables. It is
   incomplete, though (it missed the UPDATE), and it carries no confidence.
3. **M7 code adapter: undecided.** It is not "positive", so it is not adopted by
   default. M7 would need routes, config reads and DB access per handler. Graphify
   gives functions and imports. Re-test it there, against M7's own questions.

## Reproduce

```
python -m venv /tmp/g && /tmp/g/bin/pip install "graphifyy[sql]==0.9.125"
/tmp/g/bin/python -I -c "from pathlib import Path; from graphify.extractors.sql import extract_sql; \
  print(extract_sql(Path('tests/fixtures/schema-change/0002_fee.sql')))"
ecvt change tests/fixtures/schema-change
```
