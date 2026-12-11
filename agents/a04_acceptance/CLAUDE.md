# 04 · Acceptance Agent — Sub-Project Instructions

> Inherits from root `CLAUDE.md`.

## Agent Role (deferred to M11; ADR 0049 Proposed)
Parse business acceptance criteria into testable form and run gap analysis (missing coverage).

## Scope Boundary
This agent does ONE job (above). Orchestration, routing, and cross-agent
context belong to the Manager Agent — do not duplicate them here.

## Working Rules for This Directory
- `SKILL.md`: max 3 pages
- `system_prompt.md`: max 2 pages
- `eval_dataset.jsonl`: 10+ test cases before this agent is "done"
- Iterate prompts in Claude Project 04; keep changes in this dir.
