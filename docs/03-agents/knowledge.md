# Agent Spec — Knowledge (a09)

Code: `agents/a09_knowledge/agent.py` · CLI `ecvt knowledge`, `ecvt impact --knowledge` (`ecvt/cli.py`)
· Version 2.0 (M7-T1, #124; measured M7-T2, #137, #143, #144) · ADRs 0017, 0029, 0041, 0044

**Status:** Built (M7-T1), opt-in. No new work in Etap 3 (ADR 0044 Rejected; `ROADMAP.md` § Etap 3 dışında).

## 1. Role and format

Remembers which kinds of link changed a replay in past changes, and raises the
impact mapper's `untouched` to `rerun` where they did (ADR 0041).

| Planned (ADR 0017) | Built (ADR 0041) |
|---|---|
| agent loop: which past failures are relevant; storage, retrieval, embedding | **code only**: no model call, no embedding (Project 00, 2026-12-08, per ADR 0041) |

`system_prompt.md` is a placeholder saying there is no prompt; `tools.json`
holds the shapes a09 writes, not a model tool. The wider "lessons and known
issues" library is **not built** (ADR 0041, `agents/a09_knowledge/CLAUDE.md`).

## 2. Pipeline position

Rule 4 lists Knowledge last: it learns from the end of past flows (impact +
a07's replay). It acts inside impact mapping, after the model and before the
route. Not a Manager stage (`agents/a01_manager/` does not call it).

| Entry | Does |
|---|---|
| `ecvt knowledge runs/ -o runs/knowledge.json` | `learn(flows)` → `knowledge.json` (`write_knowledge`) |
| `ecvt impact --change … --scenarios … --knowledge runs/knowledge.json` | `hint_impact` after the model |
| `ecvt pr prepare --knowledge` | the same, in the PR workflow (`action.yml`) |
| `scripts/knowledge_benchmark.py`, `scripts/private_replay.py --knowledge` | measurement (M7-T2) |

## 3. Signature

`<change kind>|<item changes>|<path edge types>|<expectation>`, e.g.
`contract|type|exercises>accepts|success` (`signature`):

- change kind: the record's `kind`;
- item changes: what happened to the scenario's elements (`changed` if untyped), sorted, `+`-joined;
- path edge types: the walk path's edge types, in order; no path → no signature;
- expectation: `success` / `refusal` / `mixed` from `expected_status` (`expectation`).

## 4. Inputs / outputs

| | Contract |
|---|---|
| Learn, in | past flows `runs/change-<id>/`: `change.json`, `impact.json`, `regression.json`, the scenario set; a flow without a replay is skipped |
| Learn, out | `knowledge.json`: `{schema_version "1.0", sources, signatures: {sig: {change: [seen, changed]}}}` |
| Hint, in | one `ImpactRecord` being written, its change record, the scenario set |
| Hint, out | `impact.json` (schema 1.1): a raised entry gets `label: rerun`, `decided_by: hint`, `hint {signature, seen, changed, changes}`; the record gets `knowledge {source, changes, excluded, signatures, hints}` |

Rules (`Knowledge.observe`, `hint_for`, `apply_hints`):
- changed = any a07 class but `unchanged`; racy and `only_before` / `only_after`
  scenarios are left out. Ground truth is never read.
- A hint fires only on a **model** `untouched` when the signature has
  ≥ `MIN_SEEN` 3 observations from ≥ `MIN_CHANGES` 2 other changes, changed in
  ≥ `MIN_RATE` 50 %.
- The change being mapped is always excluded (leave-one-change-out).
- Never lowers a label, never touches rule or walk decisions, keeps the model's
  quote (reason is prefixed).

## 5. Eval

`agents/a09_knowledge/eval_dataset.jsonl`, 16 python-check cases graded by
`eval_checks.py`: 16/16, $0 (CHANGELOG; `docs/10-roadmap/etap2.md` M7-T1). Bar ≥ 80 % (ADR 0041;
gate `gates/M7.yaml`, G7-2a). Reproduce: `python scripts/reproduce.py a09-eval`.
Unit tests: `tests/test_knowledge.py`, `tests/test_knowledge_benchmark.py`,
`tests/test_private_knowledge.py`.

## 6. Measurement (`docs/09-evaluation/knowledge.md`, n = 10)

| Target | Hints off P / R | Hints on P / R | Hints | Hint precision |
|---|---|---|---|---|
| wallet (8 changes) | 0.600 / 0.890 | 0.600 / 0.890 | 0 | – |
| IKYS, time-ordered 4 / 3 (ADR 0044) | 0.571 / 0.5 | 0.444 / 0.5 | 15 | 0.067 (1 of 15) |

- Wallet: 0 hints by construction — at most two changes of a kind, and
  leave-one-change-out needs two others.
- IKYS: learning from fix-commit reach marks 88–91 % of reached scenarios as
  changed, so signatures cannot tell links apart. ADR 0044 **Rejected**; IKYS
  gets no hints from this source.

## 7. Cost

$0: no model call. The hints reuse the impact mapper's model output.

## 8. Limits

- No benefit shown on either target; `--knowledge` stays opt-in as the tool that
  measured it (ADR 0044).
- Needs replayed flows: a fresh target has none and gets no hints (ADR 0041).
- Thresholds are constants in `agent.py`; unchanged by M7-T2 (ADR 0041, `knowledge.md`).
- IKYS has no a07 replay (ADR 0038); only aggregate rates leave its machine.
- Not built: embeddings, a model step, the lessons / known-issues library.
