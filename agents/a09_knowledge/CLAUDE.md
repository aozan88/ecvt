# 09 · Knowledge Agent — Sub-Project Instructions

> DRAFT — inherits from root `CLAUDE.md`. Full version later.

## Agent Role (v2.0, M7)
Learn from past change flows which kinds of link changed a replay, and hint the
impact mapper — by code, after the model — to re-run what it would have left
untouched (ADR 0041, M7-T1). No model call, no embedding. The wider library of
lessons and known issues is not built yet.

## Scope Boundary
This agent does ONE job (above). Orchestration, routing, and cross-agent
context belong to the Manager Agent — do not duplicate them here.

## Working Rules for This Directory
- `SKILL.md`: max 3 pages
- `system_prompt.md`: max 2 pages
- `eval_dataset.jsonl`: 10+ test cases before this agent is "done"
- Iterate prompts in Claude Project 09; keep changes in this dir.
