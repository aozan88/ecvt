# Architecture diagrams (v2)

> M7-T4. Five views, each one Mermaid block that GitHub renders. The prose is in
> [architecture.md](../architecture.md) and [pipeline.md](../pipeline.md); decisions in
> [docs/11-decisions](../../11-decisions/).

## 1. System context

Two ways in: a run against a target (M1–M4), and a change against a scenario set
(M5–M7). Both end in reports; change flows feed a09.

```mermaid
flowchart LR
  subgraph trig[Triggers]
    CLI[ecvt CLI]
    UI[ecvt serve · browser]
    N8N[n8n webhook]
    PR[GitHub PR · impact-on-pr.yml]
  end
  subgraph runs[Run: find defects]
    M[a01 Manager] --> D[a02 Domain Intelligence] --> S[a03 Scenario Generator]
    S --> E[a05 Execution] --> V[a06 Evaluation]
  end
  subgraph flow[Change: follow it]
    CH[change folder] --> CR[typed change record] --> G[(domain graph)]
    G --> I[impact mapper] --> RT[route] --> DL[a03 delta]
    RT --> RP[replay before / after] --> R7[a07 Regression]
  end
  CLI --> M & CH
  UI --> M
  N8N --> UI
  PR --> CH
  E <-->|plugin · HTTP| T[(target system)]
  RP <--> T
  V <-->|MCP| ES[ecvt-eval]
  V --> A8[a08 Reporting]
  R7 --> A8
  R7 -->|flows| K[a09 Knowledge] -.hints.-> I
```

System-specific logic stays in `plugins/` (rule 5); the private replay reads a manifest
outside the repository and writes only aggregate rates.

## 2. Change flow

One change, start to end (`ecvt impact --before-url --after-url`, `runs/change-<id>/`).

```mermaid
flowchart TD
  C[change.yaml + files before / after] --> AD{adapter by kind}
  AD -->|api| A1[OpenAPI diff]
  AD -->|config| A2[settings diff]
  AD -->|schema| A3[SQL diff]
  AD -->|decision · integration| A4[document → rules, one model call]
  AD -->|code| A5["C# methods, private replay"]
  A1 & A2 & A3 & A4 & A5 --> REC[change record: items, evidence]
  REC --> GB[graph before + after]
  GB --> RU[rules: direct hits]
  RU --> WK[walk: what depends on a changed element]
  WK --> SEL{selection}
  SEL -->|walk| OUT
  SEL -->|model| MO[model classifies, quotes]
  SEL -->|hybrid| FI[model filters the walk's candidates]
  MO & FI --> HI[a09 hints: may raise untouched → rerun]
  HI --> OUT[impact.json: invalidated · rerun · untouched]
  OUT --> RO{route}
  RO -->|generate_delta| DE[a03 delta: new cases for the change]
  RO -->|ask_human| HU[question for a person]
  RO -->|rerun_only| RP
  DE --> RP[replay on before and after]
  RP --> A7[a07 diff: newly failing · fixed · still failing]
  A7 --> A8[a08: Dev · QA · Business reports]
  A7 --> A9[a09 learns from the flow]
```

## 3. Domain graph (schema 1.2)

Every node and edge carries evidence (source + JSON Pointer) and a confidence:
`explicit` › `inferred` › `validated` › `unknown`. Since 1.2 a node may carry `owner` /
`department` (ADR 0042).

```mermaid
flowchart LR
  SC[scenario] -->|exercises · observes| OP[operation]
  SC -->|exercises| AT[attribute]
  SC -->|asserts| RL[rule]
  OP -->|accepts · returns · reads · writes| EN[entity]
  OP -->|accepts · reads · writes| AT
  EN -->|has_attribute| AT
  OP -->|calls| CO[code]
  CO -->|calls| CO
  OP -->|step_of| WF[workflow]
  CK[config_key] -->|governs| OP
  RL -->|constrains| AT
  DC[decision] -->|decides| RL
```

`governs`, `constrains` and `decides` point from the controlling element to what it
controls; every other edge points from the dependent to what it depends on. The walk
follows dependency, so it reaches a scenario from any element it depends on.

## 4. PR workflow

```mermaid
sequenceDiagram
  participant GH as GitHub PR
  participant WF as impact-on-pr.yml
  participant PI as ecvt pr (action.yml)
  participant B as base app, port 8001
  participant H as head app, port 8000
  GH->>WF: pull_request (examples/wallet-api/**)
  WF->>PI: prepare: base files via git show, diff, impact
  Note over PI: walk by default ($0).<br/>impact:model label → model, ECVT_PR_MAX_USD cap
  opt impact:delta label or ECVT_PR_DELTA=1
    PI->>PI: a03 delta, cached by the diff's hash
  end
  PI->>B: replay rerun scenarios
  PI->>H: replay rerun scenarios
  PI->>PI: finish: a07 diff base → head
  alt same repository
    WF->>GH: create or update one comment
  else fork
    WF->>WF: job summary only, no secret
  end
```

A scheduled job (`main`) replays the frozen set on main every night.

## 5. Selection modes and hints

```mermaid
flowchart TD
  S[each scenario] --> R{a rule hits it?}
  R -->|yes| RD[label by rule · decided_by rule]
  R -->|no| W{the walk reaches it?}
  W -->|no| U0[untouched]
  W -->|yes| M{selection}
  M -->|walk| RW[rerun · decided_by walk]
  M -->|model| MC[model: invalidated / rerun / untouched, with a quote]
  M -->|hybrid| HF{model quotes why it is outside?}
  HF -->|yes| HU[untouched or invalidated · decided_by model]
  HF -->|no, or the call failed| RW
  MC --> K{untouched and a09 hint?}
  HU --> K
  K -->|signature seen ≥ 3 times, ≥ 2 changes, changed ≥ 50 %| RH[rerun · decided_by hint]
  K -->|no| KEEP[keep the label]
```

Hints only raise (ADR 0041): they never lower a label, never touch a quote, and leave the
change being mapped out of what they learned from.
