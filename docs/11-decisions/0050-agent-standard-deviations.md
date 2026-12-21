# ADR 0050 — Agent standard v1.1: recorded deviations and three new rules

**Status:** Accepted (2026-12-21, by the owner, #PRNUM; with M8-T0's review)
**Date:** 2026-12-11
**Context:** `docs/ecvt-agent-standards-v1.md` (l. 9–10) asks for an ADR per deviation.
The M8-T0 check of a02 and a09 (`docs/11-decisions/README.md` § Deviations) found four
deviations that no ADR records. Each came from a measured or structural decision made
later than the standard (ADR 0017, 0018, 0025, 0041), not from neglect. The standard
predates the role-format decision: it assumes every agent is a model loop with a
skill, a prompt and tools.

**Decision (proposed):**
- **Eval bar ≥ 80 %, all agents.** The standard's "≥ %75" (l. 248, 259) and ADR 0005
  l. 15 read 80 % for ECVT; gates have applied 80 % since M1 (`gates/M2.yaml`) and the
  root `CLAUDE.md` says so. ADR 0005's body is Accepted and stays as written; this ADR
  is the record of the bar.
- **Code-only roles keep the agent files in a reduced shape** (ADR 0017, 0018, 0041):
  - SKILL.md: Role / Inputs / Steps / Outputs / Commands / Notes. No anti-pattern or
    trigger section, because no model reads it. One line says so.
  - `system_prompt.md` and `tools.json`: N/A or output shapes (as a05 under ADR 0018).
  - Eval scoring `python-check` is allowed (code checks code). Its case mix follows the
    role's risks. a09's `safety` cases stand in for "negative" (3 / 4 / 6 + 3 safety),
    not the standard's 60 / 25 / 15 %.
- **Folder names are `aNN_snake`, not kebab-case** (standard l. 25): a folder must be a
  valid Python package name (root `CLAUDE.md`, Agent ↔ Project Code Map).
- **ADRs live in `docs/11-decisions/`**, not `docs/adr/` (standard l. 10).
- **Standard v1.1 adds three rules** (kickoff addendum, 2026-12-11):
  1. **Evidence before decision.** In every output schema the evidence / reasoning field
     comes before the decision field (`verdict`, `route`, `status`), so the model writes
     the grounds first. Applied when an agent's schema is next touched (a06 in M9's
     accuracy revision); no schema changes in M8 for this alone.
  2. **What code can check is not `llm-judge`.** A criterion verifiable by code (a field,
     a count, a quote, a schema) is scored by `python-check` / `schema-valid`; the judge
     only scores what code cannot.
  3. **`python-check` is an official scoring type**, beside `keyword-match`,
     `schema-valid`, `llm-judge`.
  - Eval hygiene stays as written: ≥ 12 cases, ≥ 2 negative cases per model agent (a03,
    a05, a06 brought up to it in M8-T13).
- **The standard is corrected, not forked.** Its affected lines get a pointer to this ADR
  in M8 (agent standard v1.1), so the next reader does not rediscover the gap.

**Consequences:** The four deviations become recorded choices and v1.1 is the standard's
version; the index table points
here. a02's 2 tools conform (l. 139–140) and need nothing. ADR 0017's a09 row (agent
loop) was superseded in practice by ADR 0041 (code); ADR 0041 did not name 0017, and this
ADR records the link.

**Alternatives Considered:**
- Make a09 conform (anti-patterns, LLM-judge cases): rejected. Text no model reads.
- Lower the bar to 75 % to match the standard: rejected. Gates have run at 80 %.
- One ADR per deviation: rejected. Four one-line decisions with one cause.
- Rule 1 as a prompt instruction only: rejected. Field order in a strict schema is what
  the model emits in; a prompt line is weaker.
- Rename folders to kebab-case: rejected. Breaks imports.
