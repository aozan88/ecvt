# ADR 0039 — A changed document line belongs to its section; the walk starts there (amends ADR 0035)

**Status:** Accepted (owner, 2026-12-08: benchmark v2 walk selection R 0.417 → 1.0 at $0)
**Date:** 2026-12-03
**Context:** M6-T3 measured DocAdapter's effect on benchmark v2 as zero. The adapter
(M6-T2a) makes each section of a decision or integration document a node and links
the section's `rule` node to what it names (`METHOD /path`, a field or key in
backticks; `inferred`). Two pieces were missing. `ecvt impact` did not add the changed
document to its graph. Nothing mapped a changed line to its section: a rule change
carried only the id the model gave it (ADR 0035). Without a model the document was
not read at all, so the walk selected nothing for c7 and c8.

**Decision:**
- **The graph holds the changed document.** `graph_before(record, …)`, now the one
  builder for every impact caller (CLI, flow export, benchmarks), adds both versions
  of the document with DocAdapter under one name, `document`. A section is then one
  node whether it changed, was added or was removed. Each version keeps its own
  source (`document_before`, `document_after`) for evidence.
- **A changed line belongs to its section, by code.** An added line falls in its
  section of the new version, a removed line in its section of the old one. A blank
  line changes nothing (`changed_sections`, `section_of`).
- **Without a model** each changed section is a change item `rule:document#<section>`
  (added / removed / changed, the section's first sentence before and after). It
  replaces the single `unsupported` item. The walk starts from the section's `rule`
  node: a section that names nothing reaches nothing.
- **With a model** each rule the model states carries `section`, the section its quote
  is in. The walk starts from that section as well as from the link step's links.
  The scenarios keep the model's rule as their element.
- Labels are unchanged: a rule change is the model's to interpret. Without a model a
  reached scenario is `rerun` ("the change document was not read").

**Consequences (walk, $0):** v1 unchanged (P 0.259 / R 0.241). v2 selection recall
0.417 → 1.0, precision 0.218. c8 selects exactly its five. c7 selects both of its two
among 22, because D-2 names `POST /transfers`. D-3, reworded only, names nothing and
reaches nothing. The rule router now asks c7 and c8 for new cases, as their truth
does. With a model, precision may fall where a section names more than the rule
changes; the paid v2 run measures it.

**Alternatives Considered:**
- Ask the model to name the section: rejected. Code knows the line of every quote;
  a model call would only add cost and a way to be wrong.
- Use DocAdapter's nodes only when no model runs: rejected. The model's link step
  then misses what the section names, and the two modes would walk different graphs.
- Start from the section's `decision` node: rejected. `decides` adds no target; the
  `rule` node is where the named parts hang.
