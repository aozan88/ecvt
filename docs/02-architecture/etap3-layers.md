# Etap 3 layers · around the pipeline, not inside it

> v0.2 · 2026-12-11 · Plan: Master Plan v9 (v8 § 7, § 8 unchanged). Federation is a contract
> only until GA demand (v9 D-12); every impact decision carries provenance (D-10). Status per layer: `ROADMAP.md`.
> Nothing here is built yet. The decisions are Proposed ADRs (0045–0049) and are
> settled in their milestones.

Etap 3 takes ECVT to someone else's system. Five layers are added **around** the
existing pipeline. The pipeline itself does not change: change record → graph walk /
impact → route → a03 delta → replay (a05) → a06 / a07 → a08 report
([`architecture.md`](architecture.md), [`diagrams/`](diagrams/README.md)). No layer adds a
continuously running LLM agent (ADR 0043, 0044; v8 D-7).

```mermaid
flowchart LR
    subgraph SYS[Target system · owned by its team]
        R[(repo)] --- D[(docs)] --- DB[(DB schema<br/>SP · view · trigger)] --- I[(integrations)] --- API[(API · env)]
    end
    subgraph ECVT[One ECVT per domain]
        AL[Access layer<br/>ecvt.yaml sources:<br/>ADR 0045]
        W[Watchers<br/>deterministic · M10]
        CR[Change record]
        P[Existing pipeline<br/>walk → impact → route → delta → replay → a06/a07 → a08]
        SEC[Security<br/>egress · redaction · prod read-only<br/>allowlist · rate · kill switch]
        AU[(audit.jsonl<br/>ADR 0046)]
        AC[Agent Console + Settings<br/>M9]
    end
    HUB[(Federation registry<br/>git · ADR 0047)]
    PROV[Model provider]
    SYS --> AL
    AL --> W --> CR --> P
    AL --> P
    P -->|send_to_model only| SEC --> PROV
    P -->|HTTP replay| SEC --> API
    AL -.-> AU
    SEC -.-> AU
    P -.-> AU
    AC -->|writes ecvt.yaml| AL
    AC -.-> AU
    P -->|surface + impact request / response| HUB
```

| Layer | Job | Fixed rule | MS · ADR |
|---|---|---|---|
| **Access layer** | One `sources:` list in `ecvt.yaml` (repo, docs, db, integration, target). Adapters get what it opened; none opens a path, URL or DSN itself. `ecvt init` writes it, `ecvt doctor` checks it | Credentials are env / secret names only. DB reads schema; rows off by default. Doctor stops on DB write permission | M8-T1 / T2 · 0045 |
| **Security** | Egress policy + redaction (KVKK / GDPR patterns) per source `send_to_model`; `egress.jsonl`. Run safety: environment label, prod = GET / HEAD / OPTIONS, host allowlist, rate limit, kill switch. Server auth: `POST /runs` token, callback allowlist, loopback default. Injection hardening (ADR 0030 extended) | `--no-model` = zero provider traffic (tested). No side-effecting model tool. PR comment escaped | M8-T3 / T4 / T6 |
| **Audit** | Append-only `audit.jsonl` per run: trigger, config and source hashes, egress refs, decisions with evidence and source label, output hashes, cost. `ecvt audit show / export`, retention | Hashes and pointers, never content or credentials. Settings changes are audited too | M8-T7 · 0046 |
| **Watcher → change record** | Git push / PR, migration, config / flag, document hash, external OpenAPI / AsyncAPI, deploy webhook → the same typed change record `ecvt change` writes. Replaces the n8n flow's direct run | Deterministic code; no LLM listens. A watcher is a system setting in `ecvt.yaml` | M10 |
| **Agent Console + Settings** | Per agent: settings, eval, cost, recent decisions with evidence; watcher settings. Writes `ecvt.yaml` | Every change is an audit event | M9 |
| **Federation v0** | Each domain's ECVT publishes its surface (`ecvt surface export`); a git registry builds producer → consumer edges and routes impact requests; answers come back as summaries | Hub holds no credentials and no internals. Transport may change after GA; the surface and request / response schema do not | M10 · 0047 |

**What leaves the machine** (Beta SECURITY.md builds on this):

- to the model provider: only sources marked `redacted` or `true`, after redaction,
  each send a line in `egress.jsonl`;
- to the target: HTTP requests the environment allows;
- to the registry: the domain's surface and impact summaries.

Nothing else leaves.

**Unchanged:** graph schema (ADR 0028; new node types `test`, `criterion`, flag / cron
are additive), measurement rules (ADR 0025), spend switches (ADR 0031), privacy of
institutional systems (ADR 0032, 0038). The PR default stays walk, $0, no secret.
