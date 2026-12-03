# ADR 0029 — The impact mapper decides by rule and walk first, and asks the model only what the contract leaves open

**Status:** Accepted (Ozan, 2026-12-03)
**Date:** 2026-12-03
**Context:** M5-T4 maps a typed change record (M5-T3) to the frozen scenarios: which
are `invalidated`, which must be re-run, and why (ADR 0026). The graph (ADR 0028)
gives every scenario's link to what it exercises, but not what a change *means*: c1
adds an optional field, yet its document changes what a replayed transfer returns; a
settings file never states which operation a key governs; a business rule (c5) has no
diff at all. A model can read that; it cannot be the whole mapper, because selection
is scored without a judge and must be repeatable where the contract already decides.

**Decision:** `ecvt/impact.py`, three steps, code first.
- **Link (model, only if needed).** A changed setting with no edge, or the rule of a
  change with no diff, is linked by one call to operations and attributes from a closed
  list: `governs` for a setting, `constrains` for a rule (`rule:<change id>`). Each link
  quotes the change document; the edges are `inferred`.
- **Walk and rules (code).** From each changed element, `Graph.dependents` reaches the
  scenarios with their shortest path; `constrains`, `governs` and `decides` are walked
  forward, all other edges backward. Contract rules decide what the contract decides:
  a request to a removed operation or a removed field, a sent value that no longer fits
  a changed type or enum, a now-required field missing from a request that expects
  success → `invalidated`; a still-fitting value of a changed field → `rerun`.
- **Interpret (model, only for the rest).** Reached scenarios no rule decided go, with
  the document and the typed diff, to one call that labels each `invalidated`,
  `rerun`, `untouched` or `ambiguous`, quoting the document. Every quote is checked
  against the document by code; a missing or invented one is sent back.
- **Without a model** (`--no-model`): reached and undecided scenarios are `rerun` —
  the walk-only arm M5-T7 measures against.
- **Output:** `impact.json`, one entry per scenario: label, reason, `decided_by`
  (`rule` / `model` / `walk`), the change elements, the graph path with its evidence,
  and the quote. Changed elements nothing reaches are listed as `unreached`.

**Consequences:** at most two model calls per change (plus corrections), none when
rules decide all (c2).
The model never sees ground truth, scenario traces or untouched scenarios. A wrong
answer is debuggable: its path, rule or quote is in the file. Inferred links are
recorded in `impact.json`, not written back to `graph.json`. Rule coverage is the
contract's; anything subtler is the model's, and M5-T7 measures both arms.

**Alternatives Considered:**
- Model only, all scenarios in one prompt — rejected: unrepeatable where a rule
  decides, and 28 scenarios × every change in the prompt.
- Link settings by name matching (`transfer_fee_pct` ↔ `/transfers`) — rejected:
  domain guessing in core. The walk-only arm, with no link at all, is measured instead.
- One call that links and classifies together — rejected: the candidates depend on the
  links, and a single call could not show its path.
