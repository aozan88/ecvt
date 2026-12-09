# ADR 0042 — Owner and department are optional, sourced node fields (amends ADR 0028)

**Status:** Accepted (2026-12-09: a schema decision with no figure to wait for; built in #123 and tested, the wallet has no owners)
**Date:** 2026-12-08
**Context:** An impact answer says which scenarios a change touches, not whom to tell.
An enterprise target (IKYS, ADR 0038) has teams and departments, and M7's PR comment
(M7-T3) should be able to name them. ADR 0028 fixed the graph's schema; a new field
on nodes needs an ADR. Ownership is a fact someone states, not something a model can
read off a contract, and a wrong owner sends a review to the wrong person.

**Decision:**
- **Graph schema 1.2.** Nodes may carry `owner` and `department`. Both optional; each a
  list of `{value, confidence, evidence[, via]}`, sorted by value. The same value from
  two sources is one entry with both evidence items and the stronger confidence.
- **Explicit sources** (`ecvt/ownership.py`, a pass after the adapters):
  - an **ownership map**: YAML `entries`, each `nodes` (node id patterns, `fnmatch`) and
    an `owner` and/or `department`. Written by hand. Its path is `ownership.map` in the
    settings or `ecvt graph --ownership`; a private target's map is named only in
    `ecvt-settings.local.yaml`, so neither it nor its path enters the repository;
  - the contract's `x-owner` / `x-department` on an operation, its path item or a
    component schema;
  - a document's `Owner:` / `Department:` line: its section's, or every section's
    when it comes before the first heading.
- **One inferred path:** an attribute without its own value takes its entity's explicit
  ones through `has_attribute`, `inferred`, `via` the entity. No other edge carries
  ownership: an operation's owner does not own what it accepts.
- **Not a change:** `ecvt change` skips the two extensions; a new owner never moves
  a walk or a selection.
- **No model writes them.** a02 does not produce owners, and the impact walk does not
  read them.
- **Deferred:** a per-unit permission model (who may see or approve what). This ADR
  records owners; it grants nothing.

**Consequences:** A map pattern that matches no node is a warning, not an error: a
map outlives the operations a change removes. The Domain Map shows each value with
its confidence. Graphs written as 1.1 are still read (a minor bump). The landing
demo's graphs move to 1.2 with no other change: the wallet has no owners. The PR
comment (M7-T3) and reports can list the owners of what an answer reaches; that is
their decision, not this one.

**Alternatives Considered:**
- A single `owner` string: rejected. Shared code has several owners, and a bare string
  cannot say where it came from.
- An `owner` node type with `owned_by` edges: rejected for now. It makes ownership
  walkable, which nothing needs yet, and every node would need an edge to say "none".
- Infer owners from git authors or paths: rejected. Who last changed a file is not who
  answers for it; a guess here costs a wrong review request.
- Let a02 propose owners: rejected. A model has no source for it on a contract.
