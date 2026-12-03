# 08 · Reporting Agent — Sub-Project Instructions

> Inherits from root `CLAUDE.md`.

## Agent Role (v1.3, M6-T5)
The impact report of one change: Dev (which tests), QA (what to re-run), Business
(which business rules changed). Layout and every list by code (`report.py`); one
model call for the prose, in the report's language (`agent.py`; ADR 0017, ADR 0036).
The run reports (`ecvt report <run_dir>`) stay in `ecvt/audience_reports.py`.

## Scope Boundary
This agent does ONE job (above). Orchestration, routing, and cross-agent
context belong to the Manager Agent — do not duplicate them here. It decides
nothing: selection, route and verdicts are read, never changed.

## Working Rules for This Directory
- `SKILL.md`: max 3 pages
- `system_prompt.md`: max 2 pages
- `eval_dataset.jsonl`: 10+ test cases before this agent is "done"
- Iterate prompts in Claude Project 08; keep changes in this dir.
