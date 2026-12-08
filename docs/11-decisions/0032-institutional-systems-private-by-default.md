# ADR 0032 — An institution's system is private by default; IKYS ownership is not decided

**Status:** Accepted (owner, 2026-12-08: the leak check enforces it in CI with the private terms, G6-3a/3b) · for IKYS, superseded by ADR 0038 (the owner's own system)
**Date:** 2026-12-03
**Context:** M6-T0 asked who owns IKYS, so that M6-T4 (replaying its real changes)
would know what may be public. On 2026-12-03 the owner deferred that decision: M6 does
not need it, and its test can come later. ECVT is public. Its value claims rest on
public targets with ground truth (ADR 0007). Anything taken from a system an
institution runs — code, schema, data, change history, bug reports, names — would be
in the repository's history for good once pushed. A question that has no answer yet
cannot decide what may leave the machine.

**Decision:** until an ADR records otherwise, IKYS and any other system an
institution runs are treated as **not owned by this project**:
- Nothing specific to such a system enters this repository: no code, schema,
  migrations, documents, change records, scenarios, ground truth, reports or
  screenshots, and no names of people, departments or endpoints from it.
- `plugins/ikys/` stays a registered stub (ADR 0010): its name only, no
  implementation. A real one lives in a private repository that depends on ECVT,
  not the other way round.
- Work that needs such a system (M6-T4 change replay) runs on the private side, and
  only aggregate rates (selection precision/recall, catch rate, n) may come back,
  with no example in them. Until that side exists, M6-T4 and G6's "IKYS change
  replay rates" item wait. They are not replaced with a public stand-in.
- M6's public benchmark grows on `examples/` only (M6-T3: schema, decision and
  integration changes on wallet-api or another synthetic target).
- G6's leak check (no personal data, institutional data or institutional code in the
  repository, reports or Domain Map) applies regardless of this decision.

**Consequences:** M6 can proceed (M6-T1, T1a, T2, T2a, T3, T5, T6) without the
ownership answer. Nothing has to be pulled out of the history later. G6 cannot close
while its IKYS item waits: the owner either sets up the private side or moves that
item by a later ADR. If IKYS proves wholly the owner's, a new ADR may relax this for
IKYS alone.

**Alternatives Considered:**
- Decide ownership now — rejected by the owner (2026-12-03): not needed for M6.
- Assume public until told otherwise — rejected: a wrong guess cannot be undone in a
  public history; a wrong guess the other way costs only waiting.
- Replace IKYS with a synthetic "institution-like" target and call it the replay —
  rejected: it measures nothing a real change history would; it would be a third
  `examples/` target, which M6-T3 already covers.
