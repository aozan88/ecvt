# Agent Spec — Acceptance (a04)

Code: `agents/a04_acceptance/` (scaffold only) · ADRs 0017, 0026, 0049 (Proposed)

**Status:** Deferred to M11 (Etap 3). Not built.

## 1. History

| Source | Says |
|---|---|
| ADR 0017 (role formats) | a04 = "a03 mode + report code": the model decides which scenarios test which criterion; code builds a coverage table per criterion id; planned for M5 |
| ADR 0026 (change impact direction) | a04 moves to v2.x |
| `docs/10-roadmap/etap2.md` | "a04 Acceptance · v2.x · a03 modu · ertelendi"; listed under "2026 dışında · vizyon" |
| `CHANGELOG.md` | "a04 Acceptance deferred to v2.x." |
| Master Plan v8 (Project 00, not in the repo) | M11: "a04 validates criteria: met / not_met / unknown, quoted" |
| `ROADMAP.md` § M11 · Acceptance (`v2.4.0`) | an M11-start ADR on a04's role (ADR 0049, Proposed); criteria sources; a `criterion` graph node; gate: a04 eval ≥ 80 %, criterion selection n = 10 |

## 2. What exists today

- `agents/a04_acceptance/`: the five-file layout as a DRAFT scaffold.
  - `agent.py`: `run()` raises `NotImplementedError`.
  - `tools.json`: an empty `acceptance_output` schema.
  - `eval_dataset.jsonl`: one `TODO` line, no real case.
  - `SKILL.md`, `system_prompt.md`: DRAFT, inputs and outputs `TODO`.
- No code outside the folder imports it: no CLI command, no Manager stage, no
  eval adapter (`ecvt/evals.py` `ADAPTERS` lists every agent but a04), no test in `tests/`.
- README "Not measured yet" calls it a scaffold.

Nothing reads acceptance criteria today: a02 and a03 read OpenAPI only
(`domain-intelligence.md`, `scenario-generator.md`).

## 3. Open question for the M11 ADR (ADR 0049)

Which form a04 takes. The two sources disagree:

| Option | Decides | Source |
|---|---|---|
| a03 mode + report code | which scenarios test which criterion → coverage per criterion id | ADR 0017 |
| a04 validates criteria | per criterion `met` / `not_met` / `unknown`, with a quote | Master Plan v8, M11 |

The M11 ADR also settles the inputs (where criteria come from, their ids), the
output schema, the eval set and the bar. No design is fixed until then; this page
is replaced by a full spec when a04 is built.
