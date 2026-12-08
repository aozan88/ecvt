# ADR 0034 — Graphify is not adopted for schema changes; no `ecvt[graphify]` extra for now

**Status:** Accepted (owner, 2026-12-08: ECVT reads schemas with its own `SQLAdapter`; no Graphify dependency)
**Date:** 2026-12-03
**Context:** ROADMAP M6-T1a asked for a spike. Could Graphify (`graphifyy[sql]`), behind
a thin layer that maps its graph onto ECVT's `graph.json` (ADR 0028), read schema
changes as an optional extra beside the built-in `SQLAdapter` (ADR 0033)? A positive
result would also make it the candidate for M7's code adapter. The spike ran
0.9.125 in an isolated venv on the M6-T1 fixture (`docs/12-research/graphify-spike.md`).

**Decision:**
- **Not adopted for schema changes.** Graphify's SQL extractor yields tables,
  table-to-table `references`, indexes and routine `reads_from` / `writes_to`, but no
  columns, types, NULL-ability, defaults or constraints. Of an eight-statement
  `ALTER TABLE` migration it keeps only two empty stub nodes. Alembic is not read.
  ECVT's change record is column-level, so a thin mapping layer has nothing to map
  from; it would have to re-parse the SQL.
- **No `ecvt[graphify]` extra.** An extra that cannot emit the record adds 189 MB and
  35 packages for no output. `SQLAdapter` stays the only schema reader, and nothing in
  ECVT imports Graphify.
- **M7 code adapter: not decided here.** On the wallet API, Graphify gives functions,
  models and imports, but drops route paths and config reads, the two links ECVT's
  walk needs. M7 re-tests it against its own questions rather than adopting it on
  this spike.
- **Noted for M6-T3:** routine `reads_from` / `writes_to` is the kind of
  operation-to-table link the impact walk lacks. Graphify's is incomplete (it missed
  an `UPDATE` in a routine body) and carries no confidence. If M6-T3 needs such links,
  it infers them itself (ADR 0029: rules first, model where the text leaves it open).

**Consequences:** ECVT keeps a Python-only install. Schema reading has one
implementation, tested against SQL and Alembic alike. If Graphify later models
columns, the decision can be revisited: the same fixture and the `docs/12-research`
commands reproduce the comparison.

**Alternatives Considered:**
- Adopt Graphify for tables and keep `SQLAdapter` for columns: rejected. Two readers
  of the same file can disagree on names, which ADR 0027 avoided by reading both
  sides of a diff with one adapter.
- Contribute a column model upstream: out of scope for M6. Upstream's graph is about
  code structure, not data contracts.
