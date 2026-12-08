# ADR 0035 — A decision or integration document's change becomes rule changes in one model call, quoted from the changed lines

**Status:** Accepted (owner, 2026-12-08: rule extraction P 0.667 / R 1.0, n = 10, change-impact-v2) · amended by ADR 0039 (changed lines → sections, by code)
**Date:** 2026-12-03
**Context:** M6-T2. A decision record (ADR, decision log) or an integration document
changes what the system must do in prose. ADR 0027 sent these down the LLM path.
Until now a document-only change (c5) was read whole by the impact mapper's link
step, as one rule named after the change. That breaks down for a real document. A
decision log holds many decisions; a revision changes a few lines; the announcement
is often one sentence ("D-7 revised"). The rules have to come from the lines that
changed, each separately, or the walk starts from the wrong place. Rules are prose,
so code cannot state them. But code can say which lines changed, and it can check
that each rule is backed by one of them.

**Decision:** `ecvt/rule_changes.py`, called by change ingestion when `change.yaml`
has `decision: {before, after}` or `integration: {before, after}`.
- **Code:** a line diff of the two versions (`before` is optional for a new
  document), with line numbers of both. Equal versions make no call.
- **One model call** (strict tool `state_rule_changes`) returns each rule the change
  adds, removes or changes: `rule` (a slug), `change`, the rule `before` / `after` in
  one sentence, a `rationale`, and a verbatim `quote`.
- **Checked by code, sent back as a correction:**
  - The quote must come from a changed line: `+` lines, or `-` lines for a removed
    rule. A quote from an unchanged line, or a paraphrase, is refused.
  - A line `scan` flags as written to a model cannot be quoted.
  - `before` must be empty exactly for `added`, and `after` exactly for `removed`.
  - Ids are slugs and unique. An empty list is valid.
- **Record:** items `rule:<slug>` with `kind: decision | integration` and `change:
  added | removed | changed`, plus `rationale` and `quote`. The record also carries
  `document_diff`, the `suspect` lines and the call's `usage`.
- **Impact:** the link step links each `rule:` item (as it links settings) and may
  quote the announcement or the diff. The diff is fenced as `<document_diff>`
  (ADR 0030), and a flagged line routes the change to a person.
- **Without the model** (`--no-model`, the walk arm): the document stays unread, as a
  business rule's does. One `unsupported` item counts the changed lines.
- The flow view shows each rule's rationale and quote.

**Consequences:** a revision of a long decision log maps to the rules it changes,
not to the whole log. Every rule is traceable to a line. The call is paid and
non-deterministic. Its accuracy is measured on M6-T3's decision and integration
changes (n ≥ 10, ADR 0025), not assumed here: the tests here fake the model. The
announcement no longer has to restate the document.

**Alternatives Considered:**
- Read the whole new document, as c5 did: rejected. It cannot tell a changed rule
  from an old one, and it costs more on every revision.
- Parse decision records by headings: rejected. Formats vary, and a heading says
  nothing of the rule's condition or outcome.
- Two calls (find rules, then compare): rejected for now. The diff already pairs
  before with after, so one call is enough until a measurement shows otherwise.
