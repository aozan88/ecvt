# Architecture Decision Records — index

One file per decision, `NNNN-<kebab-title>.md`. Status is the first word of each
file's `**Status:**` line; amendments come from that line or the amending ADR's title.
Long titles are shortened; the file holds the full one.

| # | Title | Status |
|---|---|---|
| 0001 | [Build on Claude Agent SDK (not a Dev-Team framework)](0001-claude-agent-sdk-choice.md) | Accepted |
| 0002 | [Self-hosted n8n for orchestration (not a managed service)](0002-n8n-vs-managed.md) | Accepted |
| 0003 | [Domain-agnostic plugin architecture](0003-domain-agnostic-plugin.md) | Accepted |
| 0004 | — not used (see below) | — |
| 0005 | [Model routing: Sonnet for Manager, Haiku for subagents](0005-model-routing.md) | Accepted |
| 0006 | [Execution errors are returned as data, never raised](0006-execution-error-handling.md) | Accepted |
| 0007 | [Demo target domain + ground-truth-driven eval baseline](0007-demo-target-ground-truth-eval.md) | Accepted |
| 0008 | [Plan v7 build order: chain first, Manager last](0008-plan-v7-build-order.md) | Accepted |
| 0009 | [Subagents call the Messages API; the Manager uses the Agent SDK](0009-subagent-call-mechanism.md) | Accepted |
| 0010 | [The Manager's `plugin` slot is a string checked at run time](0010-plugin-slot-is-a-string.md) | Accepted |
| 0011 | [a03's wire schema is a union discriminated by category](0011-a03-wire-schema-category-union.md) | Accepted |
| 0012 | [Whether a03 is handed a02's DomainModel](0012-domain-model-input-to-a03.md) | Accepted |
| 0013 | [Plugin execution granularity for v1.0](0013-plugin-execute-granularity.md) | Accepted |
| 0014 | [What the ecvt-eval MCP server does, and how a06 reaches it](0014-ecvt-eval-mcp-server.md) | Accepted |
| 0015 | [Defer the demo video past v1.0](0015-defer-demo-video.md) | Accepted |
| 0016 | [Async runs on `ecvt serve`, progress from a status file](0016-async-runs-and-progress.md) | Accepted |
| 0017 | [Each remaining role is an agent, one LLM step or code, by what it decides](0017-role-formats.md) | Accepted |
| 0018 | [a05 Execution is deterministic code; its prompt and tool files are N/A](0018-a05-is-deterministic.md) | Accepted |
| 0019 | [a03 calls its tool with `strict: true`; free-form fields travel as text and lists](0019-a03-strict-tool-use.md) | Accepted |
| 0020 | [The Manager labels the request; code runs the pipeline](0020-manager-planner-mode.md) | Accepted |
| 0021 | [DomainModel holds its cross-field rules by structure, not strict sampling](0021-domain-model-rules-held-by-structure.md) | Accepted |
| 0022 | [ADR 0009 revisited with measured cost](0022-adr-0009-revisited.md) | Accepted |
| 0023 | [The judge keeps checking invariants a rule pass cannot see](0023-judge-trigger-policy.md) | Accepted |
| 0024 | [Run traces leave as OTLP; Langfuse is one receiver](0024-run-traces-otlp.md) | Accepted |
| 0025 | [Four measurement tiers: cheap on every PR, thorough between phases](0025-measurement-tiers.md) | Accepted |
| 0026 | [Change Impact: M5–M7 measure what a domain change breaks](0026-change-impact-direction.md) | Accepted |
| 0027 | [Change ingestion v1 diffs OpenAPI and config in Python, no external tool](0027-change-diff-in-python.md) | Accepted |
| 0028 | [The Canonical Domain Graph is a versioned JSON file built by code](0028-canonical-domain-graph.md) | Accepted (amended by 0040, 0042) |
| 0029 | [The impact mapper decides by rule and walk first, and asks the model only what the contract leaves open](0029-impact-mapper-rules-first.md) | Accepted |
| 0030 | [Outside text reaches a model fenced as data; flagged lines cannot carry a decision](0030-untrusted-text-fenced-and-flagged.md) | Accepted |
| 0031 | [Nothing that costs the owner money starts unless a setting allows it](0031-spend-settings.md) | Accepted |
| 0032 | [An institution's system is private by default; IKYS ownership is not decided](0032-institutional-systems-private-by-default.md) | Accepted; for IKYS Superseded (by 0038) |
| 0033 | [A schema change is read by code from DDL or Alembic migrations](0033-schema-change-by-code.md) | Accepted |
| 0034 | [Graphify is not adopted for schema changes](0034-graphify-not-adopted-for-schema.md) | Accepted |
| 0035 | [A decision or integration document's change becomes rule changes in one model call](0035-decision-documents-to-rule-changes.md) | Accepted (amended by 0039) |
| 0036 | [The report language reaches only a08's prose; selection is code and language-blind](0036-report-language-reaches-only-the-prose.md) | Accepted |
| 0037 | [Domain Map draws with Cytoscape.js, vendored, no build step](0037-domain-map-graph-library.md) | Accepted |
| 0038 | [IKYS is the owner's own system; its replay runs, documents are sanitised first](0038-ikys-is-the-owners-system.md) | Accepted |
| 0039 | [A changed document line belongs to its section (amends ADR 0035)](0039-changed-lines-to-document-sections.md) | Accepted |
| 0040 | [Methods of the code are graph nodes (amends ADR 0028)](0040-code-steps-in-the-domain-graph.md) | Accepted |
| 0041 | [a09 learns link signatures from past replays; its hints only raise untouched to rerun](0041-knowledge-hints-only-raise.md) | Accepted |
| 0042 | [Owner and department are optional, sourced node fields (amends ADR 0028)](0042-owner-and-department-on-graph-nodes.md) | Accepted |
| 0043 | [The change router is code with one capped open-case check; a01's model router is removed](0043-change-router-rules-with-open-case-check.md) | Accepted |
| 0044 | [On IKYS, Knowledge learns from what older changes' fix commits reach](0044-ikys-knowledge-learns-from-fix-reach.md) | Rejected |
| 0045 | [One access layer: `ecvt.yaml` `sources:` names what ECVT may read, and how](0045-one-access-layer-for-sources.md) | Proposed (M8) |
| 0046 | [Every run writes an append-only `audit.jsonl`](0046-append-only-run-audit.md) | Proposed (M8) |
| 0047 | [Federation v0: one ECVT per domain, surfaces in a git registry (hub-spoke)](0047-federation-v0-git-registry.md) | Proposed (M10) |
| 0048 | [Flaky separation re-runs a scenario on the base; it does not retry a received response](0048-flaky-rerun-on-base.md) | Proposed (M9) |
| 0049 | [a04's role: validate criteria against run results (supersedes ADR 0017's "a03 mode" row)](0049-a04-validates-acceptance-criteria.md) | Proposed (M11) |
| 0050 | [Agent standard v1.1: recorded deviations and three new rules](0050-agent-standard-deviations.md) | Proposed (M8) |
| 0051 | [Graph schema 1.3: `test`, `procedure` and `view` nodes; knowledge.json pinned to the graph schema](0051-graph-schema-1-3.md) | Proposed (M8) |
| 0052 | [Injection hardening: the spec is data, no model tool acts, the bot's Markdown is escaped (extends 0030)](0052-injection-hardening.md) | Proposed (M8) |
| 0053 | [The change router's open-case check (`rules+check`) is removed (amends 0043)](0053-remove-rules-check.md) | Accepted |
| 0054 | [The second real repository's truth is set before ECVT runs: co-changed tests first, blind labels second](0054-real-repo-truth.md) | Proposed (M8) |

**0004 gap.** No 0004 file exists in any commit; 0005 and 0006 were first added in
`e0d59f6` (2026-10-23) next to 0001–0003. The gap was noted as a roadmap TODO in
`96e2e39` ("ADR numbering: 0004 is missing … Fill it or note the gap") and that TODO
was dropped unresolved in `a0b7296` (both 2026-10-28). 0004 was never used and is
not reused.

## Numbers used elsewhere

Numbers that conversations or older notes used for a different decision. The files
above are authoritative; no file was ever renamed (git history has one name per number).

| Said elsewhere | Means | Note |
|---|---|---|
| "0014 — a05 N/A" (old chats) | **0018** | a05 is deterministic; its prompt and tool files are N/A. 0014 is the ecvt-eval MCP server. |
| "0015 — judge MCP server" (proposal) | **0014**, rejected alternative | 0014 puts only the rules in the server; "Judge inside the server too — rejected" (0014 l. 38). 0015 is "Defer the demo video past v1.0". |
| "ADR 0013 — POST /runs" (old proposal, archive) | **0016** (async `POST /runs`); auth in M8-T4 | 0013 is plugin execution granularity. `POST /runs` is ADR 0016; its token and callback allowlist are M8-T4 work, no ADR number reserved. |
| Etap 2 ROADMAP role table (now `docs/10-roadmap/etap2.md:54`) "a02 … strict tool, ADR 0021" | **0021** says the opposite | 0021 rejects strict tool use for a02 (0021 l. 34); a02 uses `tool_choice: any`, no `strict` (`agents/a02_domain_intelligence/agent.py:12`). Strict is 0019 (a03). Corrected in the archive copy (M8-T0). |

## Deviations from the agent standard

`docs/ecvt-agent-standards-v1.md` (l. 9–10) asks for an ADR per deviation. Checked: a02, a09.

| Agent | Standard says | Agent does | Covered by |
|---|---|---|---|
| a02 | ≤ 7 tools; "1–2 tool yeterlidir" for a one-shot forced-tool subagent (l. 139–140) | 2 tools, `emit_domain_model` + `decline_task` (`tools.json:3`, `:792`) | conforms — no ADR needed |
| a02 | eval "≥%75" (l. 248, 259) | ≥ 80 % (`docs/03-agents/domain-intelligence.md:76`, `gates/M2.yaml:64`) | stricter, so it passes the standard; 0025 tier 2 applies ≥ 80 %, but no ADR records the bar change and 0005 l. 15 still says ≥ 75 % — 0050 |
| a02 | `agent.py` via `AgentDefinition` (l. 178) | Messages API, forced tool (`agent.py:11–12`) | 0009 |
| a09 | SKILL body "When to use → Steps → Templates → Anti-patterns" (l. 36); ≥ 1 anti-pattern (l. 75); description says when to trigger (l. 34) | Role / Inputs / Steps / Outputs / Commands / Notes, no anti-pattern (`SKILL.md:8–43`); description has no trigger (`SKILL.md:3`) | 0050 |
| a09 | system prompt in five XML sections (l. 82); tools in tool-use format (l. 134) | `<role>` only, "no model call" (`system_prompt.md:1–7`); `tools.json` holds output shapes, no tool (`tools.json:2`) | 0041 (no model) + 0017 l. 27–28 / 0018 (N/A files) |
| a09 | `scoring`: keyword-match \| schema-valid \| llm-judge (l. 217) | all 16 `python-check` (`eval_dataset.jsonl:1`, `eval_checks.py`) | 0041 l. 28 |
| a09 | 60 / 25 / 15 % happy / edge / negative (l. 218–221) | 3 / 4 / 6 + 3 `safety` (`eval_dataset.jsonl:12`) | 0050 |
| a02, a09 | folder `kebab-case` (l. 25) | `aNN_snake` | root `CLAUDE.md`; 0050 |

Also: 0017's table (l. 22) makes a09 an agent loop; 0041 made it code without
naming 0017. The standard's ADR path `docs/adr/` (l. 10) is this folder.

## How to add an ADR

Next free number: **0055** (highest + 1; 0004 stays unused). Start as `Proposed`,
use the format in `docs/conventions.md` (max 1 page), and once `Accepted` do not edit
the body (root `CLAUDE.md`) — a change is a new ADR that amends or supersedes it.
`/adr` drafts as `Proposed` (M8-T0). Milestone-bound drafts carry the milestone that decides them.
