# ADR 0046 — Every run writes an append-only `audit.jsonl`

**Status:** Accepted (2026-12-21, by the owner, #PRNUM; M8-T7 built; `ecvt audit export` tested)
**Date:** 2026-12-11
**Context:** On someone else's system the question after a run is: on what basis did
ECVT decide, and what did it send? Today the answer is spread over `run.json` (cost),
`impact.json` (evidence), `change.json` and Langfuse traces when on (ADR 0024). None is
append-only, none records what left for the model provider, and none records which
config and source versions a decision came from. Master Plan v8 § 7 lists
"denetlenebilirlik" as an M8 control.

**Decision (proposed):**
- **One `audit.jsonl` per run, append-only.** Written by code only, one JSON line per
  event; a line is never rewritten. Each line has `ts`, `run_id`, `seq` and the hash of the
  previous line, so a gap or an edit is visible.
- **Events:**
  - `trigger`: who or what started the run (CLI, PR, watcher, page), with the
    `ecvt.yaml` hash;
  - `source`: per source read, its id and content hash (ADR 0045);
  - `egress`: a reference to the `egress.jsonl` line (bytes, hash, redaction count);
  - `decision`: the decision, its evidence pointer and source label (`walk`, `model`,
    `rule`, `hint`, `human`);
  - `output`: hash of each written artifact;
  - `cost`: per model call.
- **No content in the audit:** hashes, ids and pointers only. Credentials and source text
  never appear.
- **`ecvt audit show <run>` and `ecvt audit export [--since] [--format jsonl|csv]`**;
  `export` verifies the hash chain first.
- **Retention:** `audit.retention_days` in `ecvt.yaml`; pruning removes whole run files,
  and the prune itself is an audit event.
- **Settings changes are audited** too (Agent Console, watchers, M9 / M10).

**Consequences:** A reviewer can replay "what was read, what was sent, what was decided"
from one file without the model. Small storage cost per run. The hash chain proves an
edit, not prevents it; signing is a K / GA question (commercial audit export).

**Alternatives Considered:**
- Extend `run.json`: rejected. It is rewritten during a run and is not an event log.
- Langfuse as the audit store: rejected. Optional, off by default, and it holds content.
- Signed log (Sigstore / KMS) now: deferred. New infrastructure before Beta.
- Store full prompts: rejected. The audit would become a second copy of the data.
