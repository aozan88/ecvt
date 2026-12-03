# ADR 0028 — The Canonical Domain Graph is a versioned JSON file built by code

**Status:** Accepted (Ozan, 2026-12-03)
**Date:** 2026-12-03
**Context:** Change Impact (ADR 0026) asks which scenarios depend on what a change touched.
a02's DomainModel (ADR 0021) cannot answer that: it holds no scenarios, its relations are
id lists without evidence, and a model rebuilds it each run, so its ids are not stable.
The change benchmark (M5-T1) shows the answer must be semantic — c4 touches 2 of the 20
scenarios that post `/transfers` — and the impact mapper (M5-T4) has to reach it by a
deterministic walk whose every step the Flow view (M5-T9) can justify.

**Decision:** one canonical graph per target state, `graph.json`, written and read by code.
- **Envelope:** `schema_version` (semver; a reader refuses an unknown major), `target`,
  `sources` (id, kind, path, sha256 of each input), `nodes`, `edges`. Written sorted, so
  two builds of the same inputs are byte-identical.
- **Nodes** `{id, type, name, attrs}`, eight types: `entity`, `attribute`, `rule`,
  `operation`, `workflow`, `config_key`, `decision`, `scenario`. Ids are derived from the
  source, never generated (`operation:POST /transfers`, `attribute:TransferIn.amount`,
  `config_key:transfer_fee_pct`, `scenario:fz-11`), so a change's before and after graphs
  can be compared node by node. `owner` / `department` are reserved (M7-T3a).
- **Edges** `{from, to, type, confidence, evidence}`, from a closed set: `has_attribute`,
  `accepts`, `returns`, `reads`, `writes`, `constrains`, `governs`, `decides`, `step_of`,
  and the scenario edges an impact walk ends on: `exercises`, `observes`, `asserts`.
- **Evidence on every edge:** at least one `{source, pointer}` — a JSON Pointer into a JSON
  or YAML source, a line range into text. An edge without evidence is not written.
- **Confidence:** `explicit` (a source states it), `inferred` (derived: a02's inferred
  rules, M6's DocAdapter), `validated` (a run observed it; evidence adds `run:<id>#<scenario>`),
  `unknown` (raised but not settled — kept so the gap stays visible). a02's `declared` maps
  to `explicit`.
- **Built by code:** adapters (M5-T2b) emit nodes and edges from their sources; a02's one
  model call adds only `inferred` rules and workflows; scenario edges come from scenario
  steps and `traces` (M5-T2). Reading and walking need no model call.
- **Storage:** the file and plain Python. No graph database, no new dependency; Graphify
  (M6-T1a) is optional and maps into this schema, never the reverse.

**Consequences:** an impact answer is a walk from changed nodes back to scenario nodes,
carrying its path and each edge's evidence — what the Flow view shows and what makes a
wrong answer debuggable. Name-derived ids make a rename look like a removal plus an
addition; v1 treats it so, and rename detection waits for a measured need. The DomainModel
stays a02's output contract and is still not given to a03 (ADR 0012); the graph is the
derived index the note on ADR 0012 anticipated. The schema is ours and changes by ADR.

**Alternatives Considered:**
- A graph database (Neo4j, Memgraph) — rejected: a service for a few hundred nodes, and
  nothing to diff in a PR.
- `networkx` — rejected for now: walks this size need no library.
- Extend the DomainModel — rejected: a model's per-run output, without scenarios or evidence.
- Graphify's or an RDF/OWL schema as canonical — rejected: someone else would own our contract.
- Generated ids (UUIDs) — rejected: two builds of one target could not be compared.
