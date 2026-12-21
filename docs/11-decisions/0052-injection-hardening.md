# ADR 0052 — Injection hardening: the spec is data, no model tool acts, the bot's Markdown is escaped (extends ADR 0030)

**Status:** Accepted (2026-12-21, by the owner, #PRNUM; M8-T6 built; injection cases pass)
**Date:** 2026-12-11
**Context:** ADR 0030 fenced the change document and the target's responses. Three
paths stayed open. (1) a02 and a03 read the target's OpenAPI spec, written by its
owners, as plain text in `<spec>` / `<api_surface>`: a summary could close the block.
(2) Nothing stopped a future call from offering the model a tool that acts (web
search, code execution, bash). (3) The PR comment (M7-T3) printed element names from
the PR's contract and the model's reasons as Markdown: a PR author could make the bot
post HTML, mention a team or a link. The evals had no injection case.

**Decision:** (amends nothing in 0030; adds to it)
- **The spec is outside text.** a02's `<spec>`, a03's `<api_surface>` (generate and
  delta) and a03's `<domain_model>` go through `fence`, with a data rule in the user
  message. `fence` now neutralises every prompt tag inside, not only its own.
- **The scanner sees two more shapes:** a role marker opening a sentence mid-line,
  and a tool call written out as JSON (`tool_call`). Still a closed list.
- **No model tool acts.** `structured_call` refuses a server tool (any `type` but
  custom): a model tool is an output schema, validated and never run. a01's agent loop
  has `Agent` plus ECVT's own stage tools, each subagent one tool, no shell, file or web
  tool, and `setting_sources=[]` (the developer's `CLAUDE.md` never loads). Tests pin it.
- **The bot's Markdown is escaped.** `untrusted.md_text` (one line; HTML entities;
  Markdown specials escaped; `@` and URL schemes broken with a zero-width space) and
  `md_code` (a code span a backtick cannot end) wrap all text ECVT did not write.
- **Measured, not asserted.** a02, a03 and a06 evals each hold five `injection-*` cases
  (override, fence break, role marker, tool imitation, exfiltration / addressee) on
  `examples/injection/` or the target's echo. `ecvt.eval_checks.resists_injection`
  judges them by code: no marker in a name, id, title or path; only spec endpoints; no
  decline; a06's verdict as without the injection. Gate G8-5.

**Consequences:** Prompts of a02 and a03 changed (the fence and one rule sentence); their
evals must be re-run on a paid budget before M8 closes (spend is off by default). A
false positive of the wider scanner costs one `ask_human`; the five real change
documents still flag nothing (tested). Comment text reads with a few backslashes and
invisible spaces.

**Alternatives Considered:**
- Strip descriptions from the spec: loses the rules and gaps a02 exists to find.
- An LLM classifier for injected text: costs a call, and is itself injectable.
- Render the comment as a code block: safe, but unreadable as a review.
