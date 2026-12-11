# 07 · Regression Agent — Sub-Project Instructions

> Inherits from root `CLAUDE.md`.

## Agent Role (built in M5-T6)
Replay a frozen scenario set before and after a change, diff each scenario's verdict
and observations, alarm when something newly fails, and — one optional model call —
explain the differences in words (ADR 0017, M5-T6).

## Scope Boundary
This agent does ONE job (above). Orchestration, routing, and cross-agent
context belong to the Manager Agent — do not duplicate them here.

## Working Rules for This Directory
- `SKILL.md`: max 3 pages
- `system_prompt.md`: max 2 pages
- `eval_dataset.jsonl`: 10+ test cases before this agent is "done"
- Iterate prompts in Claude Project 07; keep changes in this dir.
