# 05 · Execution Agent — Sub-Project Instructions

> Inherits from root `CLAUDE.md`.

## Agent Role (MVP)
Run scenarios against the target system through a plugin's `execute(scenarios)`
(ADR 0013) and record every response verbatim. Deterministic code, no model call
(ADR 0009, ADR 0018). Implemented plugins: `rest_api`, and `wallet` on top of it;
`manual`, `ikys` and `solar` are stubs.

## Scope Boundary
This agent does ONE job (above). Orchestration, routing, and cross-agent
context belong to the Manager Agent — do not duplicate them here.

## Working Rules for This Directory
- `SKILL.md`: max 3 pages; it holds the real contract (ADR 0018).
- `system_prompt.md` and `tools.json` are N/A notes; nothing reads them (ADR 0018).
- `eval_dataset.jsonl`: 10+ test cases before this agent is "done"
- No prompt to iterate. A model step (e.g. repairing a scenario) starts with a new
  ADR, not by filling the N/A files (ADR 0018). Keep changes in this dir.
