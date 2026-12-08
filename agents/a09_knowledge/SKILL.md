---
name: knowledge
description: Learn from past change flows which links changed a replay, and raise the impact mapper's untouched to rerun where they did (code only).
---

# Knowledge Agent (a09, M7-T1, ADR 0041)

## Role
Remember what past changes did. A scenario linked to a change the way others were,
whose replays then changed, should not be left out just because this time the model
read nothing in the document about it.

## Inputs
- Past change flows (`runs/change-<id>/`, from `ecvt impact --before-url --after-url`):
  `change.json`, `impact.json`, a07's `regression.json`, the scenario set. A flow
  without a replay is skipped: a prediction alone observed nothing.
- For a hint: one `impact.json` being written, its change record and scenario set.

## Steps
1. **Signature** (code) per reached scenario:
   `<change kind>|<item changes>|<path edge types>|<expectation>`, e.g.
   `contract|type|exercises>accepts|success`.
2. **Learn** (code): per signature and past change, `[seen, changed]`; changed = any
   a07 class but `unchanged`. Racy and one-sided scenarios are left out. Ground truth
   is never read.
3. **Hint** (code, after the model): the model's `untouched` → `rerun`,
   `decided_by: hint`, when the signature has ≥ 3 observations from ≥ 2 other
   changes and changed in ≥ 50 %. The change being mapped is always left out
   (leave-one-change-out). Never lowers a label; never touches rule or walk
   decisions; keeps the model's quote.

## Outputs
- `knowledge.json` — `{schema_version, sources, signatures: {sig: {change: [seen, changed]}}}`.
- In `impact.json` (schema 1.1): the raised entry's `hint` (`signature`, `seen`,
  `changed`, `changes`) and the record's `knowledge` (`source`, `changes`,
  `excluded`, `signatures`, `hints`).

## Commands
- `ecvt knowledge runs/ -o runs/knowledge.json`
- `ecvt impact --change <folder> --scenarios <set> --knowledge runs/knowledge.json`
- `python scripts/eval_runner.py agents/a09_knowledge/eval_dataset.jsonl --skip-judge` ($0)

## Notes
- The thresholds are constants in `agent.py` (`MIN_SEEN`, `MIN_CHANGES`, `MIN_RATE`);
  M7-T2 measures whether hints pay (hint precision, paired runs at n = 10).
- For IKYS, M7-T2 learns from older changes and tests on newer ones (time split).
