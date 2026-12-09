# ADR 0041 — a09 learns link signatures from past replays; its hints only raise untouched to rerun

**Status:** Accepted (2026-12-09, M7-B: on the wallet no hint fires, 0 of 26 signatures, so selection is unchanged and nothing is lowered, as the decision requires; whether hints pay is left to the IKYS time-split measurement, and the thresholds stay constants until it says otherwise)
**Date:** 2026-12-08
**Context:** The impact mapper (ADR 0029) asks the model only what the contract leaves
open, and the model's `untouched` is where recall leaks: on M5–M6 the misses were
scenarios the walk reached and the model, reading the document, let go. ECVT keeps
every change flow it replays (`impact.json` + a07's `regression.json`), so it already
knows which of those links changed a replay before. Project 00 (8 Dec) chose a simple
a09: no embedding, no model, and spend the saved time on hybrid selection (M7-T1b).

**Decision:**
- **Signature** of a reached scenario: change kind, what happened to the elements it
  depends on (`changed` when no typed item), the edge types of its walk path, and its
  expectation (`success` / `refusal` / `mixed`). Code, from `change.json`,
  `impact.json` and the scenario set.
- **Learning** (`ecvt knowledge <flows>` → `knowledge.json`): per signature and past
  change, `[seen, changed]`, where changed is any a07 class but `unchanged`. Racy and
  one-sided scenarios are left out. A flow without a replay is skipped. **Ground truth
  is never read**: the outcome is what the replays observed.
- **Hint** (`ecvt impact --knowledge`), code, after the model: a model `untouched`
  becomes `rerun`, `decided_by: hint`, when its signature has ≥ 3 observations from
  ≥ 2 other changes and changed in ≥ 50 % of them. The change being mapped is always
  left out (leave-one-change-out). A hint never lowers a label, never touches a rule's
  or the walk's decision, and keeps the model's quote; the entry carries the evidence
  (`hint`: signature, counts, changes) and the record says what was read
  (`knowledge`). Impact schema 1.1.
- **Eval:** 16 python-check cases ($0), ≥ 80 %.

**Consequences:** Hints trade precision for recall in one direction only: the worst a
wrong hint does is re-run a scenario that did not need it. Whether they pay is
M7-T2's measurement (paired runs, hint precision, n = 10); the thresholds stay
constants until it says otherwise. Hints need replayed flows: a fresh target has
none and gets none. For IKYS the knowledge must come from older changes only (time
split, M7-T2), and only aggregate rates leave its machine. The broader "lessons and
known issues" role of a09 is not built.

**Alternatives Considered:**
- Embeddings of change documents and nearest past change: rejected (Project 00). Eight
  wallet changes and seven IKYS changes are too few to learn a space from, and a
  similarity score cannot say why.
- Give the model the past outcomes in its prompt: rejected. It makes the class depend
  on history the model may over-weight, and costs tokens on every call; code applies
  the same rule every time and shows it.
- Let hints also lower `rerun` to `untouched`: rejected. A missed re-run is the
  failure the platform exists to prevent; precision is M7-T1b's job.
- Learn from ground truth: rejected. Truth is the benchmark's answer key; learning
  from it would grade a09 on what it was taught.
