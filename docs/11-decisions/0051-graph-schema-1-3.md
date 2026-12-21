# ADR 0051 — Graph schema 1.3: `test`, `procedure` and `view` nodes; knowledge.json pinned to the graph schema

**Status:** Accepted (2026-12-21, by the owner, #PRNUM; M8-T8 / T9 built; graph schema 1.3)
**Date:** 2026-12-11
**Context:** Graph schema 1.2 is in use: `owner` / `department` fields (ADR 0042, built
in #123). M8 adds what a real project's graph needs and 1.2 cannot hold:
- **existing tests** (M8-T8): "which of your tests break" needs a node per test and an
  edge to what it exercises;
- **stored procedures and views** (M8-T9): business logic that lives in the DB;
- **feature flags and cron / batch definitions** (M8-T9): config that decides behaviour.

a09's `knowledge.json` stores signatures made of edge types along a walk (ADR 0041). Its
own schema is 1.0 and is checked, but the *graph* schema it learned from is not. A new
node or edge type changes signatures, so old patterns stop matching without any error.

**Decision (proposed):**
- **Schema 1.3, additive.** New node types:
  - `test`: an existing test (pytest function, xUnit method, Postman request) with
    `framework` and `location` (file:line or collection path);
  - `procedure` and `view`: from the DB source's schema (ADR 0045, rows never read).
- **New edges:**
  - `tests`: test → operation. `explicit` when code reads it from the test (the path and
    method it calls); otherwise `inferred` from one strict a02 call with a verbatim quote
    from the test (cost-capped, M8-T8).
  - `reads` / `writes`: procedure / view → `entity:db.*`, from the parsed body (code).
- **Flags and cron are `config_key` nodes** with `kind: flag | cron`. They need no new type.
- **1.2 graphs stay readable** (minor bump); a 1.3 graph without tests or procedures is
  valid.
- **knowledge.json records `graph_schema`.** a09 refuses a knowledge file whose graph
  schema differs from the graph it reads, and says to rebuild it (`ecvt knowledge build`).
  It never matches silently. Test: a 1.2 knowledge file against a 1.3 graph is rejected.
- **A private target's knowledge.json lives outside the repository** (path in
  `ecvt-settings.local.yaml`, like the ownership map, ADR 0042).

**Consequences:**
- The impact walk reaches tests the same way it reaches scenarios, so the existing
  output can list "your tests" beside "our scenarios".
- Domain Map gets three node types and their filter chips.
- Knowledge must be rebuilt after the bump: on the wallet that is $0; on IKYS it is the
  private session's job.

**Alternatives Considered:**
- Tests as `scenario` nodes: rejected. A scenario is ECVT's own and has a verdict; a
  test is the target's, and its result is not ours to judge.
- A major bump (2.0): rejected. Nothing existing changes meaning.
- Let a09 ignore unknown edge types: rejected. It still shifts signatures silently.
