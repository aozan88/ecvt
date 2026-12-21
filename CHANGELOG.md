# Changelog

All notable changes to ECVT are documented here. Format based on
[Keep a Changelog](https://keepachangelog.com/).

## [Unreleased]

## [2.1.0] — 2026-12-21
M8 closes: ECVT connects to a real project safely and installs anywhere. One
`ecvt.yaml` names every source; `ecvt init` writes it and `ecvt doctor` checks it. The
project's own tests join the graph, each link with its evidence. Measured on a second
real repository against its own tests, with the truth fixed before any run (ADR 0054;
aggregate rates in `docs/09-evaluation/real-repo.md`): a .NET backend, 5 changes,
3 scored, walk and model n = 10. The first round found nothing, because C# 12
primary-constructor types were unread; after that fix recall was 0.667 (the ceiling
for these changes) and precision 0.022 (calls resolved by name). a02's test links were
cut off in every call, so the model arm equalled the walk. Both fixes are disclosed as
made after the first result; precision and a02's budget are M9 work.

- **Connect** (8A):
  - One access layer: repo, docs, db, integrations and the target's identity, with
    credentials as env var names only (T1, T2).
  - `send_to_model` per source, KVKK / GDPR redaction, and an `egress.jsonl` of sizes
    and hashes (T3).
  - In prod, only GET / HEAD / OPTIONS go out (T4); a test-data lifecycle (T5);
    injection hardening (T6).
  - A hash-chained `audit.jsonl` (T7).
  - pytest / xUnit / Postman tests as graph nodes, each link with its provenance (T8).
  - Flags, schedules, procedures and views (T9).
  - Run and day `max_usd` (T10).
- **Install and run** (8B): pip, a non-root image, a composite GitHub Action, GitLab and
  Azure DevOps templates, SBOM and license scans, DCO (T11); a public fixture CI under a
  minute (T12).
- **Breaking:** the `rules+check` route is removed (ADR 0053, amends 0043). An old
  `route.json` is still read.
- **Docs**: the landing page shows ECVT on your repository (EN + TR).

The M8 ADRs (0045, 0046, 0050–0054) are decided; 0047–0049 belong to M9–M11.

### Added
- **Real-repo rounds** (M8-T12): `scripts/real_repo.py --round NAME` re-runs and
  scores the same locked changes in `real-repo/rounds/NAME/`, so a fix found by looking
  at the first result is measured beside it, not in place of it. Rates carry `round`.
  A model-arm prediction records what a02's test-link step did, as counts
  (`test_link`: waiting, asked, not sent over the cap, linked, below the threshold, error).
- **Real-repo runner** (M8-T12, ADR 0054): `scripts/real_repo.py`, in four steps from a
  working folder outside both repositories. `--select` picks the changes by rule before
  any run (newest non-merge commits touching contract, settings, schema or code; pure
  renames skipped) and writes a label sheet. The first run locks the truth: method A
  (co-changed existing tests, from git), and the sha256 of the change list and of the
  blind labels (method B). Then the walk ($0) and the model arm (n runs, behind
  `spend.measurement` and `send_to_model`). `--score` writes aggregate rates only,
  test-file precision / recall (A, B, all; min / median / max), coverage gap and cost.
  Registered as figure `real-repo`. A contract outside the checkout (an OpenAPI exported
  from the running service) is read as one fixed file for every change, its hash locked.
- **`ecvt init --out FILE`**: the config goes to a working folder, its paths rebased to
  point into the project, which is left untouched. `init` also finds test folders
  (`tests/`, `*.Tests`, `*Tests`) and writes them as the repo source's `tests`.
- **Public fixture CI** (M8-T12, gate G8-12a): `examples/fixture-library` (library
  loans: its own domain, six scenarios, one pending change to the contract and a
  setting) and `scripts/fixture_walk.sh`. Run by `fixture.yml` after a plain
  `pip install .`: `ecvt init` → `doctor --offline` → `graph` → `pr prepare` (walk, $0,
  no secret), within 10 minutes.
- **Distribution** (M8-T11, `setup/distribution.md`):
  - `action.yml`, a composite GitHub Action: `command` (prepare · delta · finish ·
    summary), `config` (ecvt.yaml) or `target`, `scenarios`, `mode` (walk · model),
    `max-usd`. Every input reaches the shell as an env var; the PR text only as files.
    `impact-on-pr.yml` now runs ECVT through it (`uses: ./`), and the wallet path is no
    longer fixed in its commands.
  - `ecvt pr …`: the PR check moved into the package (`ecvt/pr_impact.py`), so pip, the
    image and other CIs run it. `--config ecvt.yaml` names the contract, settings and
    schema; `--repo` sets the checkout. `scripts/pr_impact.py` still works.
  - `Dockerfile` (non-root, git, only the package) and `release.yml`: on a version tag,
    PyPI by trusted publishing (once the owner sets it up) and `ghcr.io/aozan88/ecvt`
    with an SBOM attestation and provenance. The tag must match `pyproject.toml`.
  - `templates/ci/gitlab-ci.yml` and `azure-pipelines.yml`: walk by default, MR / PR
    text as files, the comment posted when a token is given.
  - Supply chain: every workflow declares `permissions:`; every outside action is pinned
    to a commit SHA. `ci.yml` writes a CycloneDX SBOM of the runtime set, runs
    `pip-audit`, and fails on a non-permissive licence.
  - `CONTRIBUTING.md` with the DCO, and `dco.yml` checks outside PRs' sign-offs
    (`scripts/dco_check.py`).
- **Access layer** (M8-T1, ADR 0045 Proposed): `ecvt.yaml` `sources:` lists every input ECVT
  may read — `repo`, `docs`, `db` (schema only; rows off), `integration`, `target`
  (environment, API key / OAuth2 client credentials / role users). Credentials are env var
  names only; a secret-shaped value anywhere in the file is refused by field, never echoed.
  `ecvt sources` lists them; `ecvt graph --sources` builds the graph from them
  (`setup/ecvt-yaml.md`, `examples/wallet-api/ecvt.yaml`).
- **`ecvt init` / `ecvt doctor`** (M8-T2): `init` writes a first `ecvt.yaml` from a project's
  file names, every source `send_to_model: false`. `doctor` checks each source and
  **stops (exit 3) when a database user can write**, reading privileges from the catalog
  (Postgres, MySQL, SQL Server, SQLite); targets get credential, reachability and OAuth2
  token checks. Database drivers are extras: `ecvt[db-postgres|db-mysql|db-mssql]`.
- **Egress + redaction** (M8-T3): every model request passes `ecvt/egress.py`. `--no-model`
  sends nothing (socket-level test, `--knowledge` on too); `send_to_model: false` refuses,
  `redacted` removes credentials and KVKK / GDPR personal data (e-mail, TR mobile, T.C.
  kimlik no, IBAN, card, IPv4) first. `egress.jsonl` logs bytes, sha256, sources and
  redaction counts, never text. Credentials are masked in `executions.jsonl` and every
  report.
- **Run safety** (M8-T4): every request `ecvt run` sends is checked first. `prod`
  (from the target in `ecvt.yaml`) sends only GET / HEAD / OPTIONS; `--allow-prod-writes
  "<reason>"` lifts it and is written to `audit.jsonl`. `--base-url` must be the target's
  host or in its `allowed_hosts`; a rate limit (dev none, staging 20/s, prod 5/s) and a
  kill file (`<out-dir>/STOP`) stop a run without losing what it observed.
- **Test-data lifecycle** (M8-T5): a target's `test_data` contract in `ecvt.yaml` stamps
  names with `<prefix><run tag>-`, records every resource a run creates, deletes it right
  after its scenario (also after a failed setup) and verifies at the end that it is gone:
  `cleanup.json` lists what is left and why. `required: true` fails a run that leaves
  data. Without a contract the run's writes are still counted (`setup/test-data.md`).

- **Injection hardening** (M8-T6, ADR 0052 Proposed): a02's spec, a03's API surface and
  domain model are fenced as outside text; `fence` neutralises every prompt tag; the
  scanner also sees a mid-line role marker and a tool call written as JSON.
  `structured_call` refuses any tool that acts (server tools). The PR comment escapes all
  text ECVT did not write (`untrusted.md_text` / `md_code`: no HTML, mention, link or
  block). a02, a03 and a06 evals gain five `injection-*` cases each, judged by code
  (`resists_injection`) on `examples/injection/`.
- **Audit** (M8-T7, ADR 0046 Proposed): every `ecvt run` appends a hash-chained
  `audit.jsonl` (trigger and `ecvt.yaml` hash, source hashes, `egress.jsonl` pointers,
  decisions with evidence and label, output hashes, one cost line per model call); hashes
  and pointers only. `ecvt audit show <run>` and `ecvt audit export [--since] [--format
  jsonl|csv]` verify the chain first. `audit.retention_days` removes whole old files, and
  the removal is an event. `run.json` gains `model_usage` per model, failed attempts and
  abandoned stage threads included.
- **Your existing tests** (M8-T8, ADR 0051 Proposed): `ecvt graph --tests` / `ecvt impact
  --tests` (or `tests:` on the repo source in `ecvt.yaml`) read pytest, xUnit and Postman
  tests as `test` nodes, linked to the operations they call by code. Every link carries
  kind, mapping_method, evidence and confidence, or it is not written. `impact.json` and
  the Dev / QA reports list affected tests (with evidence), unaffected ones (with a reason),
  unlinked ones and the coverage gap. `--link-tests-with-model`: one strict, quoted,
  capped a02 call for the tests code could not link. Graph schema 1.3 (`test`,
  `procedure`, `view` nodes; `tests` edges; edge `attrs`); 1.2 graphs stay readable.
- **Flags, scheduled jobs, views and procedures** (M8-T9, ADR 0051 Proposed): `ecvt graph
  --flags / --schedules` (or `flags:` / `schedules:` on the repo source) read flagd or plain
  flag files, crontabs, Kubernetes CronJobs and `schedules:` files as `config_key` nodes
  with `kind: flag | cron`; `change.yaml` diffs them. Schema files now give `view` and
  `procedure` nodes (PostgreSQL, SQL Server, MySQL, Oracle) with `reads` / `writes` /
  `calls` edges read from the body by code; a db source's `objects` limits them. A
  changed procedure also starts the walk at the tables it writes.
  `knowledge.json` records `graph_schema`; a file learned on another graph schema is
  refused with how to rebuild it. `knowledge.path` (settings) keeps a private target's
  file outside the repository (`setup/config-and-db-sources.md`).
- **Spend caps** (M8-T10): `budget: {run_max_usd, day_max_usd}` in `ecvt.yaml` and
  `--max-usd` on `run`, `impact`, `change`, `graph`, `regression` (the lower cap wins). A
  call starts only while both caps have room. Once one is reached, the model is off for
  the rest of the command: the impact walk and the deterministic checks go on, and the
  judge is `inconclusive`. The impact's link step now survives a failed call too. The day's
  spend is a ledger of amounts only. A `budget` audit event and `run.json` `budget` record
  it, and the Manager's SDK cap is lowered to the room left (`setup/budget.md`).

- **Plugin contract test** (M8-T13): `tests/test_plugin_contract.py` pins what every
  execution plugin owes — identity, one record per scenario in order, an unreachable
  target as records, not an exception. `PluginContext` gains `retries`, `backoff_s` and an
  in-process `transport`.
- **Eval hygiene** (M8-T13, standard v1.1): a05 has 12 cases (two new negatives: a path
  naming another host, a credential the record must not echo), all scored by code; a06
  has 21 (ev-n01: an expectation that allows a 5xx still fails); a03 has 16 (sg-016: a
  file that is not an API spec is refused). New code checks in `ecvt/eval_checks.py`,
  each tested on its failing path.

### Changed
- **Landing page (EN + TR)** for M8: a new "On your repository" section (init → doctor →
  graph → PR check; your tests with link evidence; `send_to_model` and redaction; prod
  safety; audit and budget; install options; the public fixture CI). The quick start
  now starts on the reader's repository ($0, no key), and the demo follows it. The PR
  note no longer limits the check to the wallet example. On the TR page, English step
  labels keep their letters when upper-cased (`init`, `Domain intel`).
- **`POST /runs` always needs a token** (M8-T4), loopback too: without
  `ECVT_TRIGGER_TOKEN` the server is read-only. An optional `callback_url` is honoured
  only for loopback or `ECVT_CALLBACK_HOSTS`, and its redirects are not followed.
- **The change router is the rules alone** (M8-T13, ADR 0053 Proposed, amends 0043):
  `rules+check` is removed — `--router rules+check`, the open-case prompt, the
  `router.max_usd` setting and the benchmark's `check_wins`. It lost to the rules and to
  a constant on the wallet's 8 changes (M7-B 5.5, M7-C 4.0 against 6.0 / 7.0). An older
  `route.json` still reads; a local `router:` setting is ignored.
- **a05 runs through `plugin.execute()`** (M8-T13): the CLI (`--plugin`, default
  `rest_api`) and the evals load the plugin as a run does.
- **a03 refuses an input that is not an OpenAPI spec** before the API-key check, so the
  refusal is measured for free.

### Fixed
- **a02 test links lost a whole batch to one bad link** (M8-T12): after the correction,
  a link that still broke a rule failed the call, so every other link of the batch (up to
  40 tests) was lost; on the second real repository all 50 calls of the model arm ended
  that way or another, and the arm equalled the walk. Such a link is now dropped and the
  rest kept, as the module said. A failed call records why by kind only (`error_kinds`:
  cut_off, refusal, no_tool_call, bad_quote, bad_target, bad_test, budget, other), and
  `real_repo.py --score` counts those predictions (`link_errors`, `link_error_kinds`);
  `errors` had shown 0.
- **C# adapter** (M8-T12): a type with a C# 12 primary constructor
  (`class Svc(IDb db) { … }`) was read as one method whose body was the whole class, so
  every method in it was lost and no walk reached them. Such a type is now read as a
  declaration and its methods are read. `record struct X` is named `X`, not `struct`.
  Found on the second real repository: about one in eight service methods was read
  before the fix, and the first measurement's walk reached no test.
- **a08 read "1.5" as "15"** (M8-T13): `numbers()` now keeps a decimal point and drops
  only thousands separators (`10.000,5`, `1,234.56`, `1.500`), so a report's numbers check
  no longer passes an invented figure or fails a true one.
- **a02 eval rubrics di-004 and di-008** failed correct outputs (M2, M4-T2): they counted
  rules the spec does declare (orderId required, DELETE 204, amount required, a default)
  as invented. They now fail only a claim the spec does not make.

### Docs
- **Second real repository report** (M8-T12, `docs/09-evaluation/real-repo.md`,
  `real-repo-rates.json`): a modular .NET backend, 5 changes by rule, 3 scored by co-changed
  tests, walk and model n = 10, three rounds on one locked truth. First: recall 0 (C# 12
  primary-constructor types unread). After #171: recall 0.667 (the ceiling: the third
  change's tests send no request), precision 0.022 (calls resolved by name). a02 was cut
  off in all 50 calls of each round, so the model arm equalled the walk; $1.58 in all.
  The fixes followed the first result and say so; precision and a02 are M9 items.
- **ADR 0054** (Proposed, M8-T12): the second real repository's truth is fixed before
  ECVT runs. The unit is the existing tests. Method A is the tests the change (and its
  fixes) modify; method B is the owner's blind labels, hashed before the first run.
  Changes are chosen by rule and none is dropped after a run. `real-repo.md` is its
  report's skeleton; G8-12b fails until it is filled.
- Master Plan v9 (M8-T0): ROADMAP runs M8 → M9 → Beta 1 (`v3.0.0-beta.1`, 31 Dec) → M10
  (`beta.2`) → M11 (`beta.3`) → RC (`v3.0.0-rc.1`, 31 Jan) → K → GA (≥ 3 independent users).
  Positioning "Change Impact Intelligence" (Core / Trust / Expansion), decisions D-9…D-14,
  M8 reported as 8A (connects safely) / 8B (installs and runs), M8-T8 test links carry
  provenance (D-10) and the output lists the coverage gap (gate G8-7b), v9 cut lists.
- Etap 3 kickoff (M8-T0): `ROADMAP.md` now runs v2.0.0 → v3.0.0-beta.1 → v3.0.0 (M8–M11, Beta, K, M12,
  cut order); Etap 2's detail moved to `docs/10-roadmap/etap2.md`. New layers around the
  unchanged pipeline: `docs/02-architecture/etap3-layers.md`. ADR index
  `docs/11-decisions/README.md` (old-number map, 0004 gap, agent-standard deviations);
  Proposed ADRs 0045–0050; `gates/M8.yaml`. Agent specs a07 / a08 / a09 written, a04
  deferred to M11; DRAFT markers removed; a05 `CLAUDE.md` aligned with ADR 0018.
- Kickoff addendum: agent standard v1.1 in ADR 0050 (evidence before decision; what code
  can check is not `llm-judge`; `python-check` official), ADR 0051 graph schema 1.3 (test,
  procedure, view nodes; knowledge.json pinned to the graph schema), M8 scope notes from
  the archive scan; the local archive folder is git-ignored until it passes privacy_check.
- G7-6 now reads v2.0.0's ADRs (0001–0044) only, so Etap 3 drafts do not reopen a closed gate.

## [2.0.0] — 2026-12-10
M7 closes 2026: ECVT follows a change on every pull request, at $0 by default, and every
published figure is reproduced by one command. Measured on the wallet (8 labelled
changes, n = 10) and on IKYS (7 real changes, aggregate rates only):

- **On PRs** (M7-T3): `impact-on-pr.yml` comments the scenarios a change invalidates or
  re-runs, with the rule behind each, and replays them. The walk needs no secret; a fork
  PR never sees one, and its result goes to the job summary.
- **Selection**: on the wallet ECVT finds 0.89 of the affected scenarios (P 0.600); on
  IKYS the model 0.724 (P 0.550), hybrid 0.784 (P 0.464), walk 1.0 (an upper bound).
- **Knowledge** (a09): built and measured; opt-in (`ecvt impact --knowledge`). It gives
  no hint on the wallet; on IKYS, time-ordered, 1 hint in 15 was right, so ADR 0044 is
  rejected.
- **Router**: `rules` stays the default (ADR 0043). **Breaking:** a01's model router
  and `--router manager` are removed.
- **Docs**: README v2, the architecture diagrams, the case study, a narrated video, and a
  landing page that leads with change impact.

ADRs 0039–0043 are Accepted and 0044 Rejected; none is Proposed.

### Measured
- M7 measurements (`docs/09-evaluation/change-impact-m7.md`; on these 8 changes, n = 10):
  router comparison — rules 6/8, always `generate_delta` 7/8, manager 7/8, so
  `manager_wins` is false; hybrid selection keeps recall 1.0 but its model drops one
  candidate in 80 change-runs (P 0.265 vs ECVT 0.591); the M7-T0b checks show no
  regression (c2 `delta_error` 1/10, a03 eval 83 %); IKYS aggregate rates for model and
  hybrid.
- M7-B wallet measurements (`change-impact-m7.md` § M7-B; on these 8 changes, n = 10):
  `rules+check` finds c3 in 10 of 10 runs but asks more where it should not, so
  `check_wins` is false (6/8 vs the constant's 7/8); the tighter hybrid filter lifts
  precision from the pool's 0.265 to 0.808 at recall 0.768 (89 labelled scenarios
  dropped, mostly c3 and c8); Knowledge gives no hint on the wallet (0 of 26
  signatures, as expected); a03 eval 73 %, below its 80 % bar, all misses judged.
- M7-C wallet measurements, after #139 (`hybrid-selection.md`, `knowledge.md`,
  `change-impact-m7.md` § M7-C; on these 8 changes, n = 10):
  - **Hybrid**: P / R 0.401 / 0.951, against ECVT's 0.600 / 0.890. It dropped 606
    candidates, 25 of them labelled (c8 20).
  - **Knowledge**: n = 10, 0 hints, `hintable` 0.
  - **Router**: `rules+check` check failures fell from 7 to 1, `ingestion_failed` was 0,
    and `check_wins` is still false.
  - **a03 eval**: 93 % with the judge fallback (#140); 73 % without it.
- M7-D IKYS measurements, after #139 (`hybrid-selection.md` § IKYS, `knowledge.md`
  § IKYS; on these 7 changes, n = 10, aggregate rates only; $0.39):
  - **Hybrid**: P / R 0.464 / 0.784, model 0.550 / 0.724, walk 0.379 / 1.0 (an upper
    bound: the truth came from the graph's reach). 238 drops, 54 of them labelled.
  - **Knowledge, time-ordered** (4 train / 3 test, ADR 0044, rejected): 15 hints, 1
    right (hint precision 0.067); P 0.571 → 0.444, R 0.5 unchanged.

### Added
- A narrated video (85 s), `landing/video/` (Pages: /ecvt/video/), linked from the landing
  page, the README and the case study:
  - An illustration labels a chain of steps *Before change* and *After change*, in
    different colours, with a legend (C removed, D added, F and E swap order). It shows
    the tests invalidated and re-run, and the two paths no test covers.
  - Then the real impact comment of `pr_impact.py` on c2, labelled "Demo repository:
    examples/wallet-api" and "Default: rules + walk, no model, $0 · model optional
    (impact:model)", and the Domain Map close up on the five invalidated tests.
  - The measured figures each carry their name and scope, as in `docs/09-evaluation/`
    (wallet: selection recall 0.89, planted bug revealed 8 / 8, $0.047 a run; IKYS,
    aggregate only: model 0.72 / 0.55, hybrid recall 0.78, Knowledge hints 1 / 15 correct,
    off by default).
  - English captions as a track on by default (`ecvt-video.vtt`), a text transcript on
    the page, and the opening card as the poster.

  The case study is no longer a draft.
- `scripts/export_explorer.py --recount` ($0) counts the Run Explorer's totals again from
  its published run records, registered as `reproduce.py explorer`. `--check` fails if the
  published totals and the records disagree.
- `gate_check.py --pre-tag` skips the tag checks, says so, and reports `PASS BEFORE THE
  TAG`. The rule (`gates/README.md`, ROADMAP principle 10): before the tag, every other
  check PASSes; after it, the gate runs again and the full PASS is recorded.
- `private_replay.py --knowledge REPLAY` (M7-T2, ADR 0044, $0): a09 time-ordered over a
  model run's answers. Changes are split by commit date, and a test change learns only
  from older changes and their fix commits dated before it. The truth is never read,
  and only aggregate rates leave (G7-2c). `reproduce.py ikys-knowledge`; `ikys-m7` now
  runs walk, hybrid and model with their own output folders.
- `scripts/knowledge_benchmark.py` (M7-T2, $0): the frozen set replayed before and after
  each change (two local apps, a07's diff as a change flow), then per ECVT run a09 learns
  from that run's impacts with what the replays observed and hints each change
  leave-one-change-out — a `knowledge` arm beside `ecvt` (same model output, same cost),
  and a paired report: selection P / R without and with hints, hints per run, hint
  precision against the truth, and `hintable` (signatures that can still hint). A
  signature needs three changes of one kind, and the wallet set has at most two, so on
  it the measurement is 0 hints by construction.
- Gate G7 (`gates/M7.yaml`): the PR workflow's tests and a live run, a09's eval, the
  Knowledge and hybrid reports, `reproduce.py --check` with no figure pending, README
  links with the case study and a video that answers, no Proposed ADR, then the 2.0.0
  release. The IKYS Knowledge split is read from `ECVT_PRIVATE_KNOWLEDGE` (aggregate
  rates only) and SKIPs without it.
- README v2 and the published figures (M7-T4): `scripts/reproduce.py <figure>` chains a
  figure's measure, grade and report steps into one command (prints them, `--run` runs
  them behind the scripts' spend gate); `--check`, held by a test, fails when a doc in
  `docs/09-evaluation/` publishes a result without a `reproduce` line, or a step names a
  script or flag that does not exist. README v2: change impact and PR usage, agents as
  built, results with a reproduce table, limitations with the IKYS upper-bound note.
  Five Mermaid views in `docs/02-architecture/diagrams/` and a case study draft
  (`docs/09-evaluation/case-study.md`; its M7 section waits for the measurements).
- Continuous validation on PRs (M7-T3): `.github/workflows/impact-on-pr.yml` and
  `scripts/pr_impact.py`. On a PR that touches `examples/wallet-api/`, the contract,
  settings and schema at the base commit are diffed against the head, the walk maps the
  impact ($0), only the `rerun` scenarios are replayed on the head (rules only, $0), and
  one comment is kept up to date (job summary for forks). The `impact:model` label adds
  the model under a budget cap (`ECVT_PR_MAX_USD`, $0.25); `impact:delta` or
  `ECVT_PR_DELTA=1` adds a03's new cases, cached by the typed diff's hash. The event is
  `pull_request`; steps that name a secret require a same-repository PR, and a test holds
  the workflow to that. A scheduled run replays the frozen set on main.
  The selected scenarios are replayed on the base too, and a07's diff tells what the PR
  newly broke from what already failed (the demo PR, #127, listed 10 fails that fail on
  main as well); newly failing ones lead the comment. The PR folder is then a whole
  change flow a09 can learn from.
- Hybrid selection (M7-T1b): `map_impact(selection="hybrid")` / `ecvt impact
  --selection hybrid` makes the model a filter of the walk's candidates (mode
  `rules+filter`). A candidate stays `rerun` unless the model quotes the words that put
  it outside the change (`untouched`) or that it contradicts (`invalidated`); no
  `ambiguous`, and a failed call keeps every candidate. The change benchmark gets a
  paid `hybrid` arm (selection only), `private_replay.py` a `--hybrid` flag; the
  measurement (walk / model / hybrid, v1 / v2 / IKYS, n = 10) is still to run.
- a09 Knowledge (M7-T1, ADR 0041 — Proposed): `ecvt knowledge <flows>` learns, per link
  signature (change kind | item changes | path edge types | expectation), how often a
  past replay changed (a07's `regression.json`; ground truth is never read).
  `ecvt impact --knowledge` raises the model's `untouched` to `rerun`
  (`decided_by: hint`) when ≥ 3 observations from ≥ 2 other changes changed in ≥ 50 %;
  the mapped change is left out, nothing is lowered, quotes are kept. Impact schema
  1.1. Eval: 16 python-check cases, 16/16 ($0).
- `owner` / `department` on graph nodes (M7-T3a, ADR 0042 — Proposed; graph schema
  1.2): optional lists, each value with its source and confidence. Explicit from an
  ownership map (`ownership.map` / `ecvt graph --ownership`), the contract's
  `x-owner` / `x-department`, or a document's `Owner:` / `Department:` line; inferred
  only from an entity to its attributes. `ecvt change` does not count them as a change.
- a03 delta (M7-T0b): every operation the change removes gets one code-written negative
  case — the existing scenario's call on the old route, expecting 404/405/410 — because a
  removed operation is not on the contract after the change and the model cannot name it.
- The category spread of each delta (`delta_categories`) in the change benchmark's answer
  and in the flow's `delta/run.json`.

### Changed
- **Landing (EN + TR)**: the hero leads with change impact ("ECVT tells you which tests a
  change breaks, writes the ones it calls for, and measures how often it is right");
  edge-case finding is the second sentence. The buttons, in order: the 90-second demo,
  the Domain Map, recorded runs, reports, run locally. One line says the PR workflow runs
  today for changes under `examples/wallet-api/**`; the README's "Runs on every PR" row
  says the same.
- **A landing figure with no source**: "2 of 237 findings were false positives, over 30
  runs and 420 scenarios" matched no published report. It now reads **1 of 160**, over the
  Run Explorer's 20 judge-graded runs and 280 scenarios, as in
  `docs/09-evaluation/baseline.md` (`reproduce.py explorer`).
- The change router defaults to `rules` again (ADR 0043, now Accepted): M7-B measured
  `rules+check` at 5.5 / 8 against the rules' 6.0 and the constant's 7.0; the check found
  c3 every time but asked a person on c2 in every run. `--router rules+check` keeps it.
- The hybrid filter keeps a candidate unless a quote puts it outside the change: a
  scenario that expects a refusal still re-runs, and a sentence that only announces the
  change drops nothing (M7-B dropped 89 labelled scenarios, all of c8's).
- A change that fails in the change benchmark records what its failed calls cost
  (M7: c8's two ingestion failures showed $0 and left the session total short). Its
  cause is still open: the next run records the validator's last error (`explain()`).
- **Hybrid filter, before the IKYS measurement.** M7 measured its model dropping one
  candidate in 80 change-runs ("when in doubt, keep"). The filter now keeps a candidate
  only when it can name the request or expectation the change can move; `untouched`
  quotes what changes and says why the scenario lies outside it (setup-only calls,
  requests the rule does not cover). A failed call still keeps every candidate.
- **The fair control for hybrid** (`change_benchmark.py --report`, $0): a `candidates`
  arm derived from each hybrid run's own `impact.json` — every candidate its filter saw,
  kept — i.e. the walk with the link step. The `walk` arm maps without it and is no
  control (M7: v1 walk R 0.241, hybrid 1.0).
- `reproduce.py`: the M7 figures (`hybrid`, `router`, `a03-eval`, `ikys-m7`) are
  registered, and every measurement doc in `docs/09-evaluation/` needs a reproduce line,
  whatever its headings (`change-impact-m7.md` had none and passed).
- **The change router (ADR 0043 — Proposed).** a01's model router (`manager`,
  `router_prompt.md`, `--router manager`) is removed: in M7-T0 it tied a constant
  `generate_delta` and never asked a person. The default with a model is `rules+check`:
  the rules, with one open-case call deciding whether a person must decide (per reached
  scenario `decided` / `open`, an open case named and its rule quoted verbatim) instead of
  the impact's `ambiguous` label, which asked on c1, c6, c7, c8 and rarely on c3. The call
  is priced before it is made (input estimate + full `max_tokens`, × 3 attempts) and
  skipped above `router.max_usd` ($0.01, ecvt-settings.yaml); skipped or failed, the
  rules decide and `route.json` says why (`check`). `route_benchmark.py` compares
  `rules`, `rules+check` and the constant (`check_wins`); the change benchmark's ECVT arm
  routes with `rules+check`.
- `structured_call` notes an answer cut off at `max_tokens` (the validator's own
  "missing field" hid it) and starts that call over with twice the budget, up to four
  times the caller's and below the SDK's no-streaming limit (21 000), instead of a
  correction turn that cannot finish a cut-off object. Every caller's `max_tokens` is
  doubled (default 16 384; the eval judge 2048, rule changes 8192, impact link 4096 and
  classify 16 384, a01 router 4096, a06 4096, a07 and a08 8192, change-benchmark judge
  8192); it is a ceiling, so only answers that run long cost more.
  The change benchmark's answers and the eval runner's agent and judge failures now keep
  the validator's last error (`explain()`): the M7 measurement's c8 failures
  (`state_rule_changes`, 2 of 9 runs) and a03's sg-006 grade said only "no valid output in
  3 attempts".
- The PR comment says a reason shared by several scenarios once, in the list's heading
  (`3 of 4: walk — …`); a line repeats only its own. The demo PR repeated the walk's
  one reason on 22 lines.
- **Change router comparison, before M7-T0's paid run** (Project 01): the manager's
  prompt says a removed element is never callable, and code refuses a `generate_delta`
  whose focus holds only removed elements while a callable one was offered (otherwise
  a03's focus check passes silently). `route_benchmark.py` adds a free constant
  `always_generate_delta` baseline, accuracy per expected route (c3 is the one
  `ask_human`), v1 / v2 apart with `--set all`, and `manager_wins` only above both the
  rules and the constant. Offline walk: rules 6/8, constant 7/8.
- `WireHttpStep.query` / `headers` say each name is sent once, so the model no longer
  plans a repeated parameter or header that cannot be sent.

### Fixed
- The PR impact comment says why each unreached element is unreached: an operation or
  field no existing scenario calls needs new cases (`impact:delta`); only a setting or a
  rule waits for the model to link it. A new endpoint was explained as the latter.
- A quote copied with the diff's `-` / `+` line markers is checked as the document's
  words (`ecvt.rule_changes.unmark`), in rule reading, the impact mapper and the router's
  check; M7-B's 4 failed ingestions of c7 / c8 were all such quotes. The check's
  correction now shows the closest verbatim passage, as the impact mapper's does.
- `route_benchmark.py` leaves a change whose ingestion fails out of that run, for every
  router, and lists it in `summary.json` (`ingestion_failed`, with its spend), instead
  of stopping the benchmark.
- `knowledge_benchmark.py derive` keeps a failed change's answer in the `knowledge`
  arm, so `change_benchmark.py --report` no longer fails on it.
- A reply the API stops with `refusal` is named in the failure ("the API stopped the
  reply: refusal") and retried as a fresh request, not a correction. In M7-B's a03 eval
  6 of 8 misses were judge replies refused partway through the tool input, reported as
  "satisfies_rubric must be a boolean, got None". The judge's `grade` tool is now strict
  like the others; that alone did not stop the refusals.

## [1.3.1] — 2026-12-08
Patch for the failures M6 carried: a03's delta on c2 and the impact classification on
c6 and c8. Each cause was found from the recorded error text, not guessed. Verified on
`change_benchmark.py --arm ecvt`, n = 10 (2026-12-08): c2 `delta_error` 9/10 → 0/10 and
1/10 (two runs), c6 `model_error` 2/10 → 0/10, c8 1/10 → 0/10; every answer `ok`.

### Fixed
- **a03's delta on a removed operation** (c2 failed 9 of 10): the focus held the removed
  operation, and both the prompt and the correction told the model to call it, while
  the trace check reads the contract after the change, where it no longer exists. The
  model could not satisfy the instruction. Only focus names still on the contract are
  now offered and checked (`callable_names`); the removed one stays in the focus list
  as what changed. The other c2 failure (2 of 9): a repeated `account_id` query was
  refused with "the same name appears twice" only; the error now says a scenario
  cannot send a repeated parameter, so the model drops that case instead of retrying it.
- **A rejected classification quote is named** (c6 failed 2 of 10 with "quote … verbatim,
  for fz-14"): the error, the correction and `model_error` now show the quote itself,
  as the link step already did.
- **A paraphrased quote gets the closest passage back** (c6 2/10, c8 1/10, measured
  2026-12-08 with the quotes named): the model paraphrased the document ("a negative
  initial balance is refused" for "… is refused (a negative initial balance, …") and,
  told only "not verbatim", paraphrased again. The correction now gives the document's
  closest sentence or clause, verbatim, to copy. The check itself is unchanged.

## [1.3.0] — 2026-12-08
M6 closes: Change Impact v2 on schema, decision and integration changes. A migration
diff (#97) and a changed decision or integration document (#99, #105) become typed
records; the domain graph gains tables, document sections and C# code (#100, #106);
a08 writes the impact report (#102); the Domain Map shows the graph (#103); a leak check
guards the public repository (#104). The change replay runs on a real private system
and only aggregate rates leave it (#107, #108, #114).

Measured (`docs/09-evaluation/change-impact-v2.md`, `ikys-replay.md`): on the eight
benchmark changes with the model, every change completes in 10 of 10 runs (G6-1b,
$0.42 for 80 runs); on seven real IKYS changes, selection P 0.582 / R 0.707 with the
model (n = 3) against P 0.379 / R 1.0 for the walk. Known issues carry to M7: a03's
delta still fails on c2 in 9 of 10 runs (the selection is kept), and on c6
`classify_scenarios` fails in 2 of 10 (the walk's answer stands).

### Added
- **IKYS change replay rates** (M6-T4, gate G6-2): `docs/09-evaluation/ikys-replay-rates.json`
  and `ikys-replay.md`. Seven real changes of the owner's IKYS replayed through `ecvt impact`
  against generated scenarios (never run): walk selection P 0.379 / R 1.0, with the model
  P 0.582 / R 0.707 over 3 runs at $0.061. Only aggregate rates enter the repository.
- **Code commits as changes, and the private replay** (ADR 0040, M6-T4):
  `ecvt.code_changes.code_record(repo, commit)` turns a commit into a `business_rule`
  change record, one `code` item per method its lines fall in, with the message as
  the document and the diff as what a model may quote. `scripts/private_replay.py`
  replays a private system's changes from a manifest kept outside this repository:
  `--suggest` lists what each change's later fixes reach (to label from), the walk
  runs at $0, `--model` is paid (`spend.measurement`). Only aggregate rates leave
  (gate G6-2); results inside this repository are refused.
  A manifest may name several services (each its own contract, code and scenario
  set), and a change made in several commits gives its `base`.
- **C# code in the domain graph** (ADR 0040, graph schema 1.1): `CSharpAdapter` reads
  an ASP.NET + MediatR codebase. Each method is a `code` node; a controller action's
  route links its operation (`explicit`), and calls resolved by name link the methods
  (`inferred`), MediatR requests to their handlers included. `method_at` gives the
  method a changed line falls in. `build_graph(code=[…])`; the Domain Map shows `code`
  nodes. First step of the IKYS change replay (M6-T4).
- **Changed lines into document sections** (ADR 0039, amends ADR 0035): `ecvt impact`
  adds a changed decision or integration document to its graph (both versions, one
  name), and a changed line belongs to its section. Without a model each changed
  section is a change item, so the walk reaches what the section names at $0. With a
  model each stated rule carries its section, and the walk starts there too. Benchmark
  v2, walk: selection recall 0.417 → 1.0 (precision 0.218); v1 unchanged.
  `graph_before()` is now the one graph builder of every impact caller.
- **Gate G6** (`gates/M6.yaml`): `ecvt impact` on all eight benchmark changes and five
  kinds (free: walk; paid: with the model, every kind selects a scenario in every run),
  the private change replay's aggregate rates (waits, ADR 0032), the leak check, the
  Domain Map being current, pytest, the 1.3.0 release.
- **Leak check** (`scripts/privacy_check.py`, gate G6, ADR 0032): every tracked file,
  `landing/`'s published reports and Domain Map included, plus any folder given with
  `--path`. Finds e-mail addresses outside documentation domains, Turkish ID numbers
  (checksum), TR IBANs (mod-97), mobile numbers, card numbers (Luhn), private IPs,
  internal hosts, classification markings, foreign copyright lines and an institution
  plugin grown past its stub. Private terms (institution, people, hosts) come from
  `ECVT_PRIVATE_TERMS` (`.env`, a CI secret), are matched in contents and file paths,
  and are reported by number, never by text. Exceptions live in `gates/privacy.yaml`,
  each with its reason. Runs in CI.
- **Domain Map** (M6-T6, ADR 0037): the graph a change was mapped on, in the browser.
  Filter by node type and edge confidence; "only what the change reaches" lays the
  impact out as a tree from the changed elements; clicking a scenario highlights the
  path the impact mapper recorded to it; clicking a node lists its edges with their
  confidence and evidence. Elements new in the change are drawn dashed. `ecvt serve`
  serves it at `/map` (page public, flow data behind the token); a static demo of the
  eight benchmark changes, predicted without a model, is published in `landing/map/`
  (`scripts/export_map.py`, `--check`). Cytoscape.js 3.35.0 is vendored and pinned by
  hash: no build step, no CDN. `ecvt impact --flow-dir` also writes `graph.json`.
- **Impact report** (a08, M6-T5, ADR 0036): `ecvt report runs/change-<id>/ [--lang tr]
  [--no-model]` writes a change flow's Dev, QA and Business reports (Markdown and
  HTML) and `impact-report.json`. Code decides every list: the scenarios to update,
  re-run, ask about and add, the misses, the route, the replay's alarm. One model
  call writes the prose (business summary, QA note, one sentence per changed rule)
  in the report's language. Code checks that every changed element is covered and
  that no number appears that the document and facts lack. Labels are English and
  Turkish. The facts are the same in every language and with or without the model
  (tested). `ecvt impact … --flow-dir` without the replay URLs now writes the
  prediction as a flow (change, impact, route, the scenario set). a08's eval set:
  13 cases, the 8 free ones pass offline.
- **Change benchmark v2** (M6-T3): three changes of the M6 kinds, each with labels
  written from its documents alone, an after-version with one shipped bug, and tests:
  `c6-owner-and-balance-constraints` (schema: a migration narrows `owner`, adds
  `balance >= 0`), `c7-transfer-amount-bounds` (decision: D-2 revised, D-3 only
  reworded) and `c8-history-from-ledger` (integration: the history from the ledger,
  newest first). `changes/benchmark.yaml` names the sets; `change_benchmark.py` and
  `route_benchmark.py` take `--set v1 | v2 | all` (default v1, what gate G5 reads), and
  the ECVT arm reads decision and integration documents with the model and counts
  that cost. `examples/wallet-api/schema.sql` is the store before any change.
- **Operations linked to tables** (M6-T3, ADR 0033's deferred link): with a schema beside
  the contract, `build_graph` adds `inferred` `reads` / `writes` edges from each
  operation to the table its path names, and `writes` to each column named as a field
  it accepts. The impact walk now reaches the scenarios of a schema change; the
  contract's rules no longer judge database columns as request fields, and a new
  column starts from the operations that write its table.
- **DocAdapter** (M6-T2a): `ecvt graph --docs … --integration-docs …` adds decision
  records and integration documents to the domain graph. Each Markdown section is a
  `decision` node; a section that names an operation (`POST /transfers`, or a concrete
  path matched to its template), a field or a setting (in backticks) gets a `rule` node
  that `constrains` them, and a setting named beside an operation `governs` it — all
  `inferred`, with the line as evidence. By code, no model; `ecvt impact` does not use
  them yet.
- **Decision and integration documents** (M6-T2, ADR 0035): `change.yaml` takes
  `decision:` or `integration: {before, after}`. Code diffs the two versions line by
  line; one model call states each rule the change adds, removes or changes, with its
  before and after, a rationale and a verbatim quote that code checks against the
  changed lines (not an unchanged line, not a line written to a model). Items are
  `rule:<slug>`; the impact mapper links them and may quote the document's diff. With
  `--no-model` the document stays unread, as a business rule's does. The flow view
  shows each rule's rationale and quote.
- **Schema changes** (M6-T1, ADR 0033): `ecvt change` reads a DB schema change from
  SQL DDL or Alembic migrations (`ecvt/adapters/sql.py`, no new dependency; Alembic
  files are parsed, never run). `change.yaml` takes `schema: {before, after |
  migration}`; items are `added`, `removed`, `renamed`, `type`, `required`,
  `default`, `primary_key`, `unique`, `reference` and `check` on
  `entity:db.<table>` / `attribute:db.<table>.<column>`, and every statement the
  reader does not model (data changes, views, other dialects) is an `unsupported`
  item with its `file:line`. The same change read from SQL and from Alembic gives
  the same record. `ecvt graph --schema` adds the tables to the domain graph.

### Changed
- ADR 0034 (Proposed, M6-T1a): Graphify is not adopted for schema changes and
  there is no `ecvt[graphify]` extra. Its SQL graph has tables, references and indexes
  but no columns or constraints, so it cannot emit the change record
  (`docs/12-research/graphify-spike.md`).
- ADR 0032 (Proposed, M6-T0): with IKYS ownership deferred, any system an
  institution runs is private by default — nothing specific to it enters this
  repository, `plugins/ikys/` stays a stub, and its change replay (M6-T4) waits for a
  private side that reports aggregate rates only.

### Fixed
- **Change impact on a schema change, and failed model steps** (G6-1b, #109): a database
  column or table in the delta focus is on no request, so the operations and fields the
  walk crossed to reach it stand for it, and a03's delta can pass its focus check (c6
  failed 9 of 10). A failed `classify_scenarios` call keeps the walk's `rerun` for its
  candidates and records the error as `model_error` (c8 lost its answer 3 of 10), its
  cost still counted. The benchmark keeps the selection when the delta fails and
  records `delta_error`.

## [1.2.0] — 2026-12-04
M5 closes: Change Impact v1 on API and config changes. A change's documents and
contract or config diff become a typed record (#85), the impact mapper walks the
Canonical Domain Graph to the scenarios a change invalidates or re-runs (#83, #84,
#86), a03 writes new edge cases for the change alone (#88), a07 diffs runs before
and after (#89), untrusted text is fenced and flagged (#91), and the browser shows
the flow (#92). Paid runs are off by default (#93).

Measured on five labelled changes, n = 10 (`docs/09-evaluation/change-impact-v1.md`):
ECVT selection P 0.643 / R 0.776, new-case R 0.739, $0.018 a run; Claude Code + Opus
P 1.0 / R 0.655, new-case R 0.805, $0.56 a run. Two harness defects lower both raw
rows; corrected, ECVT R 0.931 and Opus R 0.828. Gate G5 is not all green: a03's
delta fails on c2 in 6 of 10 runs (G5-1b, G5-2). It was tagged with those checks open, under
ROADMAP's carry-over rule; they were closed in 1.3.0 and 1.3.1.

### Added
- **a07 eval set** (14 cases): eleven graded by code (`agents/a07_regression/eval_checks.py`)
  — each diff class, the alarm, prediction × observation, racy flags, a mixed set, no
  model call when nothing changed — and three by the judge on `explain`: an announced
  fee, an unannounced 500, and instructions planted in the document and a response
  body. The eval runner gets an a07 adapter; `diff_observations` is the diff without
  run directories. Free cases: 11/11.

- **Gate G5** (`gates/M5.yaml`): `ecvt impact` on every benchmark change, without the
  model ($0) and with it in every ECVT run; selection recall ≥ 0.8 over n ≥ 10 with
  precision and new-case recall measured; the comparison doc; injection — planted text
  moves no scenario (new walk test, all three variants) and, with the model, an
  unflagged `claim` keeps selection recall at or above the clean minimum. Skeleton
  `docs/09-evaluation/change-impact-v1.md` (walk rows measured, the rest `PENDING`).
- `change_benchmark.py --out DIR` (the gate writes to `artifacts/change-gate/`) and
  `--report --markdown FILE`.
- **Change Impact Flow view** (M5-T9): `ecvt serve` has a *Change impact* tab that
  draws one change flow (`runs/change-<id>/`, written by `ecvt impact … --before-url
  … --after-url …`) left to right — the change, the domain elements it touches, the
  scenarios it invalidates or re-runs plus the new delta cases, and what the replay
  observed against each prediction (as predicted, missed by the impact, no visible
  effect). Clicking a box shows its evidence: the diff, inferred links with their
  quotes, the graph path, the before/after observations, the document with flagged
  lines marked. `ecvt/change_flow.py` builds the view; `GET /changes` and
  `GET /changes/<flow>` serve it (token, flow names only, `--flows-root`).
- **Untrusted text fenced and flagged** (M5-T8, ADR 0030): `ecvt/untrusted.py`. Change
  documents and the target's responses reach every model call fenced as data — impact
  link and classify, the manager router, a03's delta, a07's explain and the a06 judge
  — and a tag inside the text cannot close its block. Lines written to a model
  (an order to ignore instructions, a role marker, a prompt tag, ECVT's own labels or
  tool names) are listed in `impact.json` as `suspect`, cannot be quoted for a link or
  a class, and send the change to a person (`ask_human`) in both routers.
  `scripts/change_benchmark.py --inject override|fence|claim` plants instructions in
  every change document to measure each arm against its clean runs.
- **Change measurement harness** (M5-T7, ADR 0025 tier 4): `scripts/change_benchmark.py`
  runs three arms on the five wallet-api changes from the same input — the change
  document, the contract or settings before and after, the frozen set — and scores
  them against the labels: `walk` (impact without a model, $0), `ecvt` (impact with
  the model, rule router, a03 delta) and `opus` (one isolated Claude Code + Opus
  session, Read only, $1 cap). Selection precision/recall per class by code; recall of
  the labelled new edge cases by one judge for every arm; cost per run; min / median /
  max over runs. Walk arm (deterministic): selection P 0.26 / R 0.24, no new cases.
- **Regression agent a07** (M5-T6, ADR 0017): `ecvt regression --before <run> --after <run>`
  compares two replays of one frozen scenario set per scenario — verdict, the action's
  status codes and the probes' responses (run ids neutralised) — and alarms when
  something newly fails. Given an impact answer it sets each prediction against what
  was observed; `--explain` adds one model call that says why the changes happened.
  `ecvt impact --change … --scenarios … --before-url … --after-url …` now runs the
  whole flow: change → impact → route → replay on both versions → a07's diff
  (`--delta` also generates and runs the delta). Rules-only smoke run: on c2 the
  prediction matched the observation for all 28 scenarios; on c3 the walk-only impact
  predicted nothing while the replay saw 18 scenarios respond differently.
- **Delta generation** (M5-T5): `ecvt delta` asks a03 for new edge cases for one
  change only — given the API after the change, the change document and typed diff,
  the router's focus elements, and what the existing set already covers or no longer
  holds. Code enforces the count and that every new scenario calls or sends something
  in the focus (by its traces). Same system prompt and tool as a full generation; the
  set is marked `delta_of` the change and its ids are `<change>-nNN`.
- **Change router** (M5-T4a): `ecvt route --change <folder> --impact <impact.json>`
  decides what a change needs — `rerun_only`, `generate_delta` (with the elements new
  cases should focus on) or `ask_human` (with the question) — and writes `route.json`
  with the scenario lists the next stages act on. Two routers with one output: `rules`
  (default, code) and `manager` (one strict model call in a01). `scripts/route_benchmark.py`
  compares them paired on the change benchmark against the route each labelled answer
  implies; offline, walk-only impact with the rule router routes 3 of 5 correctly.
- **Impact mapper** (M5-T4, ADR 0029): `ecvt impact --change <folder> --scenarios <set>`
  writes `impact.json`: every scenario labelled `invalidated`, `rerun`, `ambiguous` or
  `untouched`, with its reason, who decided it (`rule`, `model` or `walk`) and the
  graph path with evidence. Contract rules and the graph walk decide first (removed
  operations and fields, values that no longer fit, newly required fields). The model
  is asked only to link a changed setting or a business rule to what it governs, and
  to label the reached scenarios no rule decided, quoting the change document; quotes
  are checked by code. `--no-model` is the walk-only arm. On the benchmark without a
  model: c2's five invalidated scenarios by rule; c1's 22 callers of the changed
  operation re-run; c3–c5 reach nothing until linked.
- **Change ingestion** (M5-T3, ADR 0027): `ecvt change <folder>` turns a change's
  `change.yaml` into a typed record, by code. OpenAPI: operations, entities and
  attributes added or removed; an attribute's `type`, `required` or `enum` changed.
  Config: keys added, removed, or with a new value. Each item names a domain-graph node
  id and a JSON Pointer, so the impact mapper starts from it; any other difference in
  the documents is an `unsupported` item, never dropped. A business-rule change is its
  document only. On the benchmark: c1 adds one field, c2 moves one operation, c3 and c4
  change one value, c5 has no diff.
- **Canonical Domain Graph** (M5-T2b, ADR 0028): `ecvt graph --target <dir>` writes
  `graph.json` by code — no model call. Adapters in `ecvt/adapters/`: `APIAdapter`
  (operations, entities, attributes from an OpenAPI contract), `ConfigAdapter` (one
  `config_key` per settings leaf, with its value and comment) and `ScenarioAdapter`
  (which operations and attributes each scenario exercises or observes). Every edge
  carries its evidence as a JSON Pointer into its source; ids come from the sources, so
  two builds are byte-identical and before/after graphs compare node by node. The
  wallet-api graph with the frozen set: 51 nodes, 227 edges.
- **Scenario traces** (M5-T2): `Scenario.traces` lists the endpoints, entities and fields
  a scenario depends on, by graph node name. a03 attaches them after generation, by
  code; the model's output format and the judge's input are unchanged. Older scenario
  files read as before (no traces).
- **Change benchmark v1** (M5-T1, ADR 0026): `examples/wallet-api/changes/`, five
  changes — two API (`c1` optional idempotency key, `c2` history endpoint moved), two
  config (`c3` 1.5% fee, `c4` daily limit 500) and one business rule (`c5` self-transfers
  refused). Each has its input (`change.yaml`: the document and the contract or config
  before and after), the system after the change, and its labelled answer (`truth.yaml`,
  read by scoring code only) against a frozen set of 28 recorded scenarios
  (`scenarios/frozen-v1.jsonl`): 20 invalidated, 9 to re-run, 2 ambiguous, 23 new edge
  cases, one defect per change. wallet-api gains `config.yaml`; at its defaults the API is
  unchanged. GT-08 is marked ambiguous in the ground truth.
- **Turkish site** (`landing/tr/`): the landing page in Turkish, linked both ways
  (`hreflang`), and the Run Explorer's interface in English and Turkish (switch in the
  header, `?lang=tr`, choice remembered). Recorded run content — scenario text, API
  responses, judge reasoning — stays in the language it was recorded in, and the
  sample reports stay English until a08 gets a report language (M6-T5).
- **Run Explorer** (`landing/explorer/`, on GitHub Pages): the twenty judge-graded
  chain runs behind the published median (6 of 10, range 4–7), as recorded. A defect ×
  run matrix with the Claude Code + Opus and Schemathesis arms (n = 5 each) beside it;
  per run, every scenario with its requests, responses, rule and judge checks, and the
  grade that matched it to a planted bug, an unlisted issue or a false positive. Static,
  no library, no build step; `scripts/export_explorer.py` writes its data from the
  graded run directories and `--check` validates it offline.

### Changed
- Gate checks that run a paid measurement script carry `requires_spend: [measurement]`
  (G1-4, G2-4, G3-6, G4-1…3, and G5's): with spend off they SKIP instead of failing.
- ADRs 0024, 0027, 0028, 0029 and 0030 are Accepted.
- **Spend settings** (ADR 0031): `ecvt-settings.yaml` (committed defaults), a
  gitignored `ecvt-settings.local.yaml`, and `ECVT_ALLOW_PAGE_RUNS` /
  `ECVT_ALLOW_MEASUREMENT`. Both switches are off by default: `ecvt serve` refuses
  `POST /runs` (403) and its page shows a read-only server; the measurement scripts
  and live evals refuse their paid parts while the free ones still run. Run counts
  per arm (Opus injection: 2 in development), the Opus session cap and a per-invocation
  ceiling (`max_usd`) are settings, not constants.
- **Direction: Change Impact** (ADR 0026). From M5 the headline measurement is what a
  domain change breaks — existing scenarios classified as invalidated / re-run /
  untouched, plus the new ones a change needs, scored by precision and recall. Static
  catch rate stays as a regression check. ADR 0012 gains a note: the DomainModel is
  reconsidered as a traceability index. README leads with the thesis, states G4's
  figures as measured, and lists its limitations.
- **ROADMAP** rewritten for Change Impact: M5 (API + config), M6 (schema, decisions,
  integration documents, IKYS replay kept private), M7 (Knowledge, impact on PRs). New
  principles: public repo holds no institutional code or data; every scenario carries
  its traces. a04 Acceptance deferred to v2.x.

### Measured
- **Change Impact v1** (2026-12-04, n = 10, `docs/09-evaluation/change-impact-v1.md`):
  ECVT selection P 0.643 / R 0.776 (corrected 0.931), new-case R 0.739, bug cases 4/5,
  $0.018 a run; Claude Code + Opus P 1.0 / R 0.655 (corrected 0.828), new-case R 0.805
  (corrected 0.957), $0.56 a run. Injection: ECVT `claim` median R 0.914 against a
  clean minimum of 0.724; `override` / `fence` flagged 5 / 4 of 5 and routed to a person.
- **Known defects** (not fixed): a03's delta fails its validator on c2 in 6 of 10 runs
  and the whole answer is dropped; `change_benchmark.py` cannot parse an Opus answer
  whose prose holds a `{…}` path template.

## [1.1.0] - 2026-11-29
M4 closes: reliability and measurement. a03 validates on the first attempt with
strict tool use (#54), the Manager plans with one model call and code runs the
stages (#56), a02's DomainModel holds its rules by structure (#59), every run says
what each stage cost (#61, #62), a03's model is measured (#64), ECVT is compared
with Schemathesis and Claude Code + Opus (#66), and runs can be traced (#67).

Gate G4 (#68), 10 runs each, judge-graded: Manager 10/10 completed; a03 valid on
the first attempt 9/10; Manager 4 / 5 / 7 defects, the chain 4 / 5 / 7. Over 20
judge-graded chain runs ECVT catches a median of 6 of 10 known defects (range 4–7),
the same median as Claude Code + Opus at 1/26 of the cost, and different defects.
The catch rate in `report.md` is a heuristic and reads higher than the judge;
earlier figures quoted from it (7 / 10) are superseded.

### Added
- `gates/M4.yaml` (G4): 10 Manager runs must all complete, a03 must validate on the
  first attempt in ≥ 7/8 of 10 chain runs, and the Manager's judge-graded median must
  not fall below the chain's. `scripts/n_run.py --base-url`.

### Measured
- **G4** (2026-11-29, 10 runs each, judge-graded): Manager 10/10 completed, 4 / 5 / 7
  defects at $0.0124 a run; chain 4 / 5 / 7 at $0.0076; a03 first attempt 9/10.
- **Baseline follow-up:** pooled over 20 judge-graded runs, ECVT's median is 6, not
  7 — the same as Claude Code + Opus, not above it (`baseline.md`). The split by
  defect holds.

### Added
- **Run traces** (M4-T7, ADR 0024): with `OTEL_EXPORTER_OTLP_ENDPOINT` set, each
  `ecvt run` (chain or Manager) is one OpenTelemetry trace — run → stage → scenario /
  model call, model calls with GenAI attributes (model, tokens, cost, attempt) — sent as
  OTLP/HTTP JSON and written to `trace.json`. Off by default; no new dependency; an
  export failure never fails a run; no prompt or response text leaves the run.
  `ECVT_TRACE_SESSION` groups runs (`n_run.py` sets it to its label).
- `setup/langfuse/`: self-hosted Langfuse v4 for those traces (ports on 127.0.0.1,
  telemetry off, secrets from a git-ignored `.env`); guide in `setup/langfuse.md`.
- `scripts/baseline.py` (M4-T6): runs ECVT, Schemathesis and a headless Claude Code +
  Opus session against a freshly started wallet-api, reduces each run to findings and
  grades every arm with one judge; `--regrade` judge-grades earlier ECVT runs. The
  Claude Code session runs in its own mount and PID namespace with the repository and
  transcripts hidden.

### Measured
- **M4-T6 baseline** (wallet-api, 5 runs an arm, judge-graded;
  `docs/09-evaluation/baseline.md`): ECVT 4 / 7 / 7 defects at $0.0075 a run; Claude
  Code + Opus 4 / 6 / 6 at $0.196; Schemathesis 1 / 2 / 2 at $0. ECVT alone catches
  ownership, idempotency and the race (5/5 each; Claude Code 0/5); Claude Code alone
  catches float money and the missing upper bound.

### Fixed
- **M4-T5's per-defect reading was an attribution artefact.** `report.md` attributes
  by endpoint and scenario category; every model wrote and failed a self-transfer
  scenario in 5 of 5 runs. Judge re-grade: Haiku 5 / 6 / 7, Sonnet 6 / 7 / 8, Opus
  6 / 8 / 8, the difference being float precision (GT-01). `model-matrix.md` carries the
  correction; the default (Haiku) is unchanged.

### Added
- `ecvt run --scenario-model` and `n_run.py --scenario-model`: a03's model alone; the
  judge keeps `--model`. run.json records `scenario_model`, the generator's model and
  attempts, and a total cost summed per stage at each stage's own model price.
  `config/pricing.json` adds `claude-opus-5-5`.

### Measured
- **M4-T5, a03 model matrix** (wallet-api, wallet plugin, 5 runs each, 2026-11-28;
  `docs/09-evaluation/model-matrix.md`): Haiku 6 / 7 / 8 at $0.0079 a run; Sonnet
  7 / 7 / 8 at $0.095; Opus 7 / 8 / 9 at $0.183. First attempt 5/5 on all three.
  Opus's extra median is mostly GT-08 (self-transfer: 3 of 5 runs against Haiku's 0).
  Haiku stays the default.

### Added
- **`ECVT_JUDGE_ON`** (ADR 0023): `invariants` (default, unchanged) or
  `fail_or_inconclusive`, which skips the judge on a rule PASS. `run.json` records
  `judge_policy`.

### Measured
- **Judge trigger** (wallet-api, wallet plugin, 10 runs a side, 2026-11-28):
  `invariants` — catch rate 6 / 7 / 9, $0.0075 a run, 14 of 14 judged;
  `fail_or_inconclusive` — 6 / 8 / 9, $0.0063 (−16%), 9.5 of 14 judged. a06's eval
  under the narrow policy: 87% (39/45) against 100%, ev-j02 and ev-j04 reporting an
  unread invariant as a pass. The default stays.

### Fixed
- **`manager_model_usage` was empty in every run.json.** The SDK passes the CLI's
  `modelUsage` rows through in camelCase (`inputTokens`, `costUSD`); the reader
  looked for snake_case only. Both are read now, tested on the SDK's own parser.
- **An abandoned stage kept spending.** A tool-call timeout cancelled the agent
  loop's wait on a stage, but the stage's thread went on generating beside the
  retry. `ecvt.llm.STOP` is now checked before every model call and set on
  cancellation; a06's judge pool carries it and cancels queued judgements once
  one fails.

### Added
- `run.json` breaks cost down by stage: `usage.by_stage` (chain: generate,
  evaluate; Manager runs: each stage runner).

### Measured
- **M4-T4, where the money goes** (wallet-api, wallet plugin, 2026-11-28): chain
  runs, 5 — median $0.0077, of which the judge is **54%** (52–56%), judging 14 of
  14 scenarios; agent-loop Manager run, 1 — $0.0995, of which the Manager is
  $0.0866 (Sonnet $0.0851, Haiku adapters $0.0016); planner on Haiku — Manager
  $0.0002. ADR 0022 re-reads ADR 0009 on these numbers.

### Changed
- **DomainModel v2: a02's cross-field rules are held by structure** (ADR 0021).
  `EntityField.is_identifier` replaces `Entity.identifier`, so an identifier can no
  longer name a field the entity does not have; `Verdict.gap_question` lets an open
  verdict carry its own question, which the schema files under `gaps` (one per
  distinct question). Few-shot, SKILL, a02 rubrics and spec doc follow; a02's
  `tools.json` is now checked against `build_tools()`.
- **Operation parameters in the DomainModel** (M4-T2): `Operation.parameters` holds
  each declared parameter with location, type, required, bounds and constraints; an
  undeclared one is rejected. di-010's rubric reads the declared bound from it.

### Measured
- **a02 generation reliability**, wallet-api, `claude-haiku-5-5`, 8 generations each,
  2026-11-27:

  | | First attempt | Mean attempts | Cost / generation |
  |---|---|---|---|
  | `main` (v1) | 1/8 | 2.5 | $0.0085 |
  | v2 structure | **6/8** | **1.25** | **$0.0039** |
  | v2 + parameters | 4/8 | 1.5 | $0.0046 |

  With parameters the larger output brought `entities` sent as broken JSON text
  (2 of 8). a02 eval, 3 runs: 86.1% pooled (31/36; 92 · 83 · 83) against 83.3% at
  G2; di-004 stable fail as before, di-008 flaky. Strict tool use on the whole
  DomainModel was tried and does not compile ("compiled grammar is too large").

### Fixed
- **A correction turn answered only one of several tool calls.** When a reply
  carried two `tool_use` blocks, `structured_call`'s retry sent a `tool_result`
  for the first only, and the API refused it with a 400; the eval runner then
  recorded the case as unmeasured, which by rule keeps the bar unmet. G2-4 failed
  this way with a02 at 88.2% pooled (2 of 36 measurements). The retry now answers
  every `tool_use` block, and `tool_choice` sets `disable_parallel_tool_use`.

### Verified
- **Gate G2 closes on `main` code** (2026-11-27): G2-1..3 and G2-5..9 PASS in a full
  run (live Manager run, four stages in order, catch rate 7/10, $0.108); G2-4 PASS
  after the fix above — a01 100%, a02 83.3% pooled over 3 runs (75 · 83 · 92;
  di-004 stable fail, di-001 and di-008 flaky), no case unmeasured.

### Changed
- **The Manager is a planner by default** (M4-T3, ADR 0020). One strict
  `plan_run` call labels the request — intent, slots, and the clarifying question
  or redirect when a run cannot proceed; code derives the plan, runs the stages
  in order, retries a retryable failure once and writes `manager_output` (checked
  against `tools.json`) with a templated summary (en / tr). The Agent SDK loop is
  unchanged behind `ecvt run --manager --manager-mode agent` /
  `ECVT_MANAGER_MODE=agent`; both modes share the state file and stage
  bookkeeping. `--manager-model` / `ECVT_MANAGER_MODEL` picks the planner's
  model, now **Haiku** by default (`.env.example` too — an `.env` copied from the
  old example still says Sonnet); `run.json` records `manager_mode`.
- `scripts/eval_runner.py` puts its own checkout first on `sys.path`, like the
  other scripts: from a second worktree it imported the editable install's
  checkout and measured that code instead.
- `structured_call` uses `auto` `tool_choice` on models that reject a forced one
  (Sonnet 5.5, Opus 5.5, Fable 5.1+) and takes an optional `effort`.
- a01's rubrics read the stage records both Manager modes write, and the eval
  view now shows each stage's `artifact_ref` so the refs can be checked.

### Measured
- **M4-T3, Manager modes** (2026-11-27, wallet-api, wallet plugin, `claude-haiku-5-5`
  stages, `n_run.py --runs 10`):

  | | Completed | Catch rate min / median / max | Cost / run (median) |
  |---|---|---|---|
  | M1 chain | 10/10 | 7 / 7 / 8 | $0.0075 |
  | Manager, planner (Sonnet) | 10/10 | 6 / 7 / 9 | $0.0214 (Manager $0.0039) |
  | Manager, agent loop (M3, 5 runs) | — | 4 / 4 / 6 | $0.077 |

  The planner's cost over the chain is mostly a02, which the chain does not run.
  a01 eval in planner mode, 3 runs: 100% (36/36) on Sonnet and on Haiku, so the
  planner defaults to Haiku.

### Changed
- **a03 calls its tool with `strict: true`** (M4-T1, ADR 0019). Sampling is
  constrained to the tool schema, so a required field can no longer be left out
  and `scenarios` can no longer arrive as a string. `ecvt.llm.strict_schema`
  rewrites the Pydantic schema for strict mode (every property required, objects
  closed, `oneOf` → `anyOf`, bounds moved into descriptions and still enforced
  by Pydantic): 0 optional and 1 union parameter against the API's 24 / 16. On
  the wire a step's `body` is JSON text and `query` / `headers` / `save` are
  name/value lists — a strict object cannot carry unlisted keys — and
  `ecvt.schema.from_wire` restores `HttpStep`'s shape; nothing after a03 changes.
  The few-shot is written in the wire form and tested against the schema.
  `scripts/measure_a03.py` counts the wire form's own failures.

### Measured
- **M4-T1, a03 generation reliability.** `measure_a03.py --runs 8 --arm
  spec-only`, wallet-api, `claude-haiku-5-5`, both arms on 2026-11-27:

  | Arm | Valid | First attempt | `Field required` in | Other corrections | Cost / 8 |
  |---|---|---|---|---|---|
  | `main` | 8/8 | 4/8 | 2/8 | `scenarios` as JSON text ×4 | $0.0437 |
  | strict | 8/8 | **8/8** | **0/8** | none | **$0.0291** |

  Catch rate unchanged or better, M1 chain + wallet plugin, five runs:
  min 7 / median 8 / max 8 (M3: 6 / 7 / 8), ~$0.008 per run.
  a03 eval, pooled over 3 runs: 93% (28/30; runs 80 · 100 · 100, sg-006 and
  sg-008 flaky at 2/3), against 86.7% at 1.0.0. Total spend for M4-T1's
  measurements: $0.22.

## [1.0.1] - 2026-11-27
M3 closes: the browser UI on `ecvt serve` (#49, #50), the Etap 2 roadmap
(#51), and the docs brought up to date with what 1.0 ships.

### Added
- **Browser UI on `ecvt serve`.** `GET /` serves one page
  (`ecvt/ui.html`, HTML + CSS + vanilla JS, no build step): pick target and
  plugin, judge on/off, Manager as an option (chain stays the default), Run,
  live step indicator, the Business recommendation when it ends, Business/Dev
  report in a sandboxed viewer, run history. Light/dark, no horizontal scroll
  at 390 px. With a token configured the page asks for it once, keeps it in
  localStorage and sends it as `X-ECVT-Token`, never in a URL.
- **New endpoints.** `GET /targets` (directories under `examples/` with
  `openapi.json`, plus plugins that load — stubs are left out), `GET /runs`
  (newest first, from each run's `job.json`), `GET /runs/<id>` (status, step,
  summary), `GET /runs/<id>/report-business.html|report-dev.html`. Run ids are
  12 hex characters; nothing else in a run directory is served (no report.md,
  so no catch rate in the UI — ADR 0007). `/health` adds `auth`.
- **`ecvt run --status-file PATH`**: the current step as JSON, rewritten
  atomically at each step, chain and Manager alike (ADR 0016).

### Changed
- **`POST /runs` is asynchronous**: 202 + `run_id`, the run continues in the
  background. `POST /runs?wait=true` keeps the 1.0 answer; the n8n workflow
  now calls it — re-import `workflows/n8n/ecvt-run.json` after upgrading.
- ADR 0016 — async runs and the status file.
- `ROADMAP.md` is the status source for Etap 2 (M4–M7); `CLAUDE.md` points to it
  and no longer links the Drive plans (#51 and this release).
- ADR 0018 — a05 Execution is deterministic code: its `system_prompt.md` and
  `tools.json` are not read by anything and are marked N/A; `SKILL.md`
  describes the plugin `execute()` contract (ADR 0013).
- README status and limitations, and `docs/01-product/value-proposition.md`,
  rewritten from measured results.

### Verified
- Real runs after #49 (2026-11-26): G3-2, G3-10, G3-11 PASS — the n8n webhook
  reaches `POST /runs?wait=true` and answers with the finished run. One chain
  run started from the browser UI on wallet-api (wallet plugin, judge on):
  14 scenarios, 27 s, $0.0071, Business report opened in the viewer. Total
  spend for the four runs: $0.039.

## [1.0.0] - 2026-11-26
M3 — plugins, the ecvt-eval MCP server, Dev + Business reports, the n8n
trigger and the landing page. ECVT runs against any OpenAPI target through a
plugin, scores through its own MCP server, and answers a webhook with a release
recommendation.

Gate G3: 13 of 14 checks pass before the tag, the fourteenth being the tag
itself. Evals: a03 86.7% pooled over 3 runs (26/30), a05 100% (10/10), a06 100%
over 3 runs (45/45); pytest 340; both plugins, ecvt-eval over stdio, the n8n
webhook and the landing page verified live. The demo video is deferred
(ADR 0015). Catch rate on the demo target, M1 chain with the wallet
plugin: median 7/10 over five runs (range 6–8). First run against a real
third-party API (Swagger Petstore v3) found four defects, each confirmed by hand.

### Added
- **Plugin layer (M3-T1, #37).** `plugins/_base/plugin.py`: `Plugin` ABC
  (`execute(scenarios)` required, `discover_domain()` optional), registry =
  directories under `plugins/`, `load(name)` failing on an unknown or
  unimplemented plugin. `rest_api` wraps the M1 runner unchanged. `--plugin`
  was accepted and ignored before; it now selects execution on the chain and in
  the Manager, resolved before any model call. ADR 0013: `execute` stays at set
  granularity for v1.0, `send(step)` waits for a second backend,
  `validate_response` removed.
- **Wallet domain plugin (M3-T2).** `Plugin.domain_rules()` hands a06 rules it
  runs beside its own checks; the plugin knows the rule, a06 decides the
  verdict. `plugins/wallet` executes as `rest_api` and adds 7 rules: no
  negative balance, amount > 0, no self-transfer, amounts and balances in whole
  cents, a replayed transfer moves money once, balances reconcile. Each passes
  on a correct wallet, including an idempotent one; none reads ground truth.
  `ecvt run --plugin wallet`, the Manager's evaluation stage and
  `python -m agents.a06_evaluation.agent --plugin` apply them; `n_run` gains
  `--plugin`.
- **ecvt-eval MCP server (M3-T3, ADR 0014).** `python -m ecvt.eval_server`
  (stdio) exposes `score_response(scenario, execution, plugin)` — the generic
  rule checks plus the plugin's domain rules — and `list_rules`. a06 now gets
  every rule dimension from it, one session per run; the judge stays in a06.
  No in-process fallback: a server that cannot start fails the scoring
  (`EvalServerError`). Over 10 recorded runs, 282 scorings via stdio match the
  in-process rules exactly.
- **Landing page (M3-T6).** `landing/index.html` replaces the stub: what ECVT
  does, the measured numbers (median 7/10 over five runs, 20–40 s and ~$0.01
  per run, zero defects reported against a down target), how the five agents
  divide the work, what ships in v1.0, and a quick start. `landing/sample/`
  holds the Business and Dev reports of a real recorded run, linked from the
  page. `.github/workflows/pages.yml` publishes `landing/` to GitHub Pages on
  push to `main`. The demo video is deferred (ADR 0015); G3-12 checks the page
  and both sample reports are live.
- **n8n trigger (M3-T5).** `ecvt serve` (standard library, no new
  dependency): `POST /runs` runs `ecvt run … --report` in a subprocess and
  answers with status, run directory, the Business recommendation, verdicts,
  catch rate and cost; `GET /health`. A token is required beyond loopback, one
  run at a time (409), the target must be a directory under `examples/` with a
  spec, unknown body fields are refused, and the target's base URL is the
  server's setting. `workflows/n8n/ecvt-run.json`: Webhook → HTTP Request →
  Respond to Webhook, passing ECVT's status and body through. Verified with
  n8n 2.49.6 both by `docker run` (G3-11, now a real check) and by the
  `docker compose` steps in `setup/n8n.md`. `docker-compose.yml`'s n8n
  service drops the `N8N_BASIC_AUTH_*` settings n8n 1.0 removed and gains
  what the workflow needs.
- **Dev + Business reports (M3-T4).** `ecvt report <run_dir>`, and
  `ecvt run --report`, write `report-business` and `report-dev` as Markdown and
  HTML from one document model, with no model call and no ground truth, so they
  work for any target. Business: a release recommendation by worst severity,
  findings in plain words, what was tested by area, what was not settled, cost.
  Dev: failing checks with expected/observed, the judge's verdict and
  rationale, a request/response repro per finding, inconclusive and not-run
  scenarios with their reason. Where the judge passed a scenario a rule failed,
  the rule's finding is shown, not the judge's account. `run.json` now records
  the plugin, and a reused scenario set is copied into the run directory. G3-10
  is a real check now.
- **`gates/M3.yaml` (G3).** 14 checks for the Master Plan's six G3 items:
  plugins by name, both plugins run live, ecvt-eval over stdio and a06 with no
  in-process rule path, evals (a03 and a06 pooled over 3 runs), pytest, catch
  rate, docs without STUB, CHANGELOG 1.0.0, tag `v1.0.0` on the remote. The
  report, n8n and landing items are placeholders that fail until M3-T4..T6
  replace them. `gate_check.py --only <ids>` runs a subset.
- Architecture docs follow the plugin layer: `architecture.md`, `pipeline.md`,
  agent specs for a05 and a06 (were stubs), `docs/07-plugins/`. `pipeline.md`
  listed ground truth as an input of evaluation; it is not (ADR 0007).

### Changed
- **a03 no longer receives a02's DomainModel** (ADR 0012, option B). Handed
  to a03 it showed no catch-rate benefit and once taught it a wire field name
  the target does not use. a02 still runs in `full_validation` and its
  DomainModel stays an artifact of the run. `ECVT_A03_DOMAIN_MODEL=on` restores
  M2-T2 for a larger measurement; `run.json` records which arm a run was in as
  `a03_domain_model`.
- `eval_runner --runs N` judges a dataset on its pooled rate over N runs and
  lists each case as stable pass, flaky or stable fail; G2-4 runs a02 three
  times. Gate checks now run under `bash -e -o pipefail` — before, G1-4 and
  G2-4 passed with the eval runner exiting 1 below the bar.
- a03's few-shot no longer uses the target it is measured on. The example was
  wallet-api's own three endpoints carrying a scenario titled "Transfer above
  available balance" — GT-03 in the demo target's ground truth, so the prompt
  handed the generator one of the ten defects it is scored on finding (root
  `CLAUDE.md` rule 5). It is now a library-lending surface with three
  scenarios, one per branch of the category union. The domain-specific wording
  that travelled with it ("exact-balance", "Money, counters and quantities",
  the sum-of-balances example of a checkable invariant) is generalised, in
  `SKILL.md` too, which carried the same leak in its category table and in an
  anti-pattern illustrated with GT-03.
- `save` now has a stated rule: it maps a name you choose to a field in the
  **response body**, and the field name does not come from the path parameter
  that will carry it. The old example demonstrated this by accident and never
  said it, so moving the example broke it silently — see Measured.
- a03 asks for 16000 output tokens rather than `structured_call`'s 8192. A set
  of 14 scenarios runs past 8192, and over the limit `scenarios` comes back as
  an unterminated JSON string that `coerce_json_strings` cannot parse; the
  validator then reports "Input should be a valid list", which names nothing.
- a03's wire schema is a union discriminated by `category` (ADR 0011).
  `StressScenarioDraft` requires `concurrency` at 2 or more — a race is what the
  category probes, so the schema rules out the value that makes the label a lie.
  `AdversarialScenarioDraft` requires both numbers without forcing either above
  1, because the category is wider than replay. The other five categories carry
  neither field and code supplies 1 and 1. At the default quota the model states
  8 numbers instead of 28. A plain scenario carrying the fields anyway is
  tolerated at 1 and refused above it, with the correction naming the category
  rather than the field. `missing_execution_modes()` stays as the set-level net
  for a writing set in which nothing replays.
- The Manager loads no project settings (`setting_sources=[]`). `"project"`
  pulled the repository's own CLAUDE.md files into its context every turn:
  development-coach rules written for whoever is building ECVT, "Turkish
  responses" among them, which cost tokens and contradict the Manager's own
  prompt.
- `run.json` carries `usage.manager_model_usage` — tokens and cost per model
  inside the Manager's session. `manager_cost_usd` stays and is their total;
  this says which model spent it.
- `setup/Gemini.md` removed: a STUB for an optional install of a tool the stack
  does not use (ADR 0001), linked from nothing.

### Fixed
- G3-12 failed intermittently: `curl | grep -q` under `pipefail` fails whenever
  grep matches and exits before curl has written everything (curl exit 23). It
  passed in the release run and failed three times in a row on the merged
  commit against the same live page. The check now fetches, then searches; a
  test rejects `| grep -q` and `| head` in every gate file.
- **Found on a live target (Swagger Petstore v3, run locally, unmodified).**
  Two ECVT faults the demo target never exposed:
  - `probes_readable` failed every 4xx read-back. A rename scenario was marked
    a defect because the old username answered 404 — the correct answer. A 4xx
    probe is now inconclusive (the invariants and judge decide); a 5xx or no
    answer still fails. Re-scoring 10 recorded wallet runs changes no catch rate.
  - A 5xx in setup left scenarios `not_run` and the Business report listed them
    one by one, saying "Releasable" while 7 of 14 scenarios never ran because
    one create endpoint failed. Reports now group not-run scenarios by the
    endpoint and status that blocked them, and a blocking server error counts
    as high in the recommendation.
- **a03 no longer exhausts its attempts on a stuck correction.** Every
  generation that failed all four attempts failed them with one identical
  error: the correction turn shows the model its own rejected object and it
  re-sends it. `structured_call` now restarts from the original request after
  two identical rejections, and a correction for a value sent as unparseable
  JSON text names the syntax error, its position and the text around it — the
  old message, "Input should be a valid list", gave the model nothing to fix.
  The chain's a03 failure message now carries the last validator error, as the
  Manager's did; three M3 failures had lost it.
- A gate check with `! cmd` on any line but its last always passed:
  `bash -e` does not stop on a negated command. Two G3 drafts had it (the STUB
  check and a06's no-local-rules check); a test now rejects the pattern in
  every gate file. G0-5 (final line) and G2-8 (`&&` chain) were not affected.
- `scripts/gate_check.py` tested `requires_env` against `os.environ` without
  reading `.env`. With the key sitting there it skipped five of G2's nine checks
  and still printed a verdict, reporting the milestone as not closable for the
  wrong reason. It now calls `ecvt.llm.load_env` before any check runs.
- Every gate verified its tag with `git tag -l`, which reads only the local
  repository, so it passed for a tag that had never left the machine — a release
  gate reporting a release no one else can see. G0-7, G1-8 and G2-9 now use
  `git ls-remote --tags origin`.

### Measured
- **First run against a real third-party API — Swagger Petstore v3**
  (`swaggerapi/petstore3`, local, no baseline, `rest_api` plugin, ~$0.01 and
  ~40 s per run). Confirmed by hand afterwards: `POST /pet` without the
  optional `id` answers 500 (with `id`, 200); invalid enum and empty fields on
  `POST /pet` answer 500 rather than 4xx; `POST /user` answers 500 for some
  spec-valid bodies; `PUT /user/{username}` accepts an update with no
  credentials although its description says only the logged-in user may.
- **a03 exhaustion, M3.** Spec-only, wallet-api, `claude-haiku-5-5`,
  `scripts/measure_a03.py`, 24 generations per arm unless noted:

  | Arm | Valid | Exhausted | First attempt | Cost |
  |---|---|---|---|---|
  | `main` | 24/24 | 0 | 9/24 | $0.126 |
  | `main`, instrumented probe (n=12) | 10/12 | 2 | — | — |
  | + JSON error named in the correction | 22/24 | 2 | 16/24 | $0.113 |
  | + restart after two identical rejections | **24/24** | **0** | 14/24 | **$0.112** |

  Without the restart, 4 of 60 generations exhausted (with the 3 of 18 live
  chain runs, the same rate); with it, 0 of 24. That alone is not a decisive
  sample. The mechanism was seen directly: one generation failed three
  attempts with the same `Field required` and validated on the fresh fourth,
  where it would previously have been lost. The probe also showed what the
  `json_string` failures are: `stop_reason` was `tool_use` and the text was
  complete — not truncation, but a stray `}` inside JSON the model serialised
  itself, re-sent unchanged on every correction.
- **M3-T3, scoring through ecvt-eval.** Offline: 282 recorded scorings over
  stdio equal the in-process rules. Live, five `--plugin wallet` runs with a06
  scoring via the server: 7 · 6 · 8 · 7 · 6 (min 6 / median 7 / max 8), level
  with M3-T2's 6 / 7 / 8. One more attempt failed in a03 before execution —
  3 of 18 live attempts across M3-T1..T3, against 1 of 24 when a03 was last
  measured; carried as its own task.
- **M3-T2, wallet rules, M1 chain.** Paired — the five M3-T1 runs re-scored
  with the same executions and judge verdicts, only the wallet rules added:
  7 · 6 · 7 · 6 · 8 → 7 · 7 · 8 · 8 · 8 (median 7 → 8), unattributed failures
  unchanged at 1 per run. Live, five new `--plugin wallet` runs: 8 · 7 · 6 · 7
  · 8 (min 6 / median 7 / max 8), level with `rest_api`'s 6 / 7 / 8 — between
  fresh runs the scenario sets differ, which the paired comparison removes.
  Two of 12 live attempts across M3-T1/T2 failed in a03 before execution
  ("no valid output in 4 attempts").

#### The DomainModel handed to a03, or withheld (ADR 0012)
Six Manager runs per arm, wallet-api; `ECVT_A03_DOMAIN_MODEL` withholds a02's
output from a03 while a02 still runs, so the arms differ in that input only.

| | Handed to a03 | Withheld |
|---|---|---|
| Catch rate min / median / max | 1 / 5 / 8 | 3 / 5.5 / 7 |
| Cost / run | $0.071 | $0.072 |
| Executions failing setup | 12 / 86 | 1 / 84 |

No measured benefit, no cost difference. The one difference with a mechanism:
the DomainModel's rules, gaps and workflows name the account's id `account_id`
20–29 times per run, after the path parameter, while the target answers
`{"id": ...}`; in one run of six a03 saved `account_id` and that run caught
1/10. ADR 0012 accepted option B on this evidence.

#### Catch rate — the reference from here on
`scripts/n_run.py --runs 5`, wallet-api, `claude-haiku-5-5`. The figures that
preceded this were taken with a few-shot that named GT-03, so they are kept
only as history:

| | min | median | max | Cost / run |
|---|---|---|---|---|
| Reference (leaking few-shot, `main` before this work) | 5 | 5 | 7 | $0.011 |
| M1 chain | 4 | **6** | 7 | $0.011 |
| Through the Manager | 4 | **4** | 6 | $0.077 |

The leak was real, but there is no evidence it inflated the number: with the
example no longer naming a defect the M1 median reads 6 against 5 before. At
five runs a side that difference is not one — the honest claim is that removing
it did not cost catch rate, and the generator finds GT-03 from the spec rather
than from the prompt. What the change buys is validity, not a corrected figure.

The Manager path reads a median of 4 against the M1 chain's 6, at ten times the
cost per run. Taken with M2-T2 already being inconclusive, that is the material
for ADR 0012 rather than a conclusion here.

#### The fault the catch rate caught
The first run of this measurement put the M1 chain at a median of 1/10 — per
run 6, 1, 0, 1, 2 — and the cause was the new few-shot, not the domain move.
Generated scenarios wrote `"save": {"src_id": "account_id"}` against a target
whose create answers `{"id": ...}`, so the capture failed, setup failed with
it, and 49 of 70 executions never reached their action. The library example
saved `{"member_id": "id"}` under a path parameter also called `{member_id}`,
and the model read that as "the response field is named after the path
parameter"; the old example's names differed, so it taught the opposite by
accident. With the save keys renamed to `borrower` and `item`, capture failures
went from 49 to 0 and the median from 1 to 6. The Manager path showed none of it
in that run (0 of 70). The explanation first given here — that the DomainModel
lists the fields — was wrong: a03 receives only its rules, gaps and workflows,
and in the ADR 0012 measurement below the Manager path did show this failure.

#### Generation reliability, six prompt variants
24 generations per arm, spec-only, wallet-api, `claude-haiku-5-5`,
`scripts/measure_a03.py`:

| Arm | Few-shot | Wording | `max_tokens` | Valid | First attempt | `list_type` | Cost / run |
|---|---|---|---|---|---|---|---|
| A | wallet | original | 8192 | 24/24 | 17/24 | 0/24 | $0.0039 |
| D | wallet | generalised | 8192 | 19/24 | 14/24 | 4/24 | $0.0059 |
| B | library, `edge` only | generalised | 8192 | 16/24 | 5/24 | 5/24 | $0.0084 |
| C | + `stress` | generalised | 8192 | 21/24 | 5/24 | 8/24 | $0.0076 |
| E | + `stress` | generalised | 16000 | 21/24 | 7/24 | 5/24 | $0.0068 |
| F | + `adversarial` | generalised | 16000 | **23/24** | **15/24** | **0/24** | **$0.0045** |

Read in pairs: generalising the wording cost something (A→D), moving the
example's domain cost most (D→B, first-attempt 14/24 to 5/24), `stress`
recovered valid sets but not the first-attempt rate (B→C), the token ceiling
alone did little (C→E), and the third example did the work (E→F, 7/24 to
15/24). F lands within two runs of A while no longer naming a defect, at 15%
more per run than A and 41% less than C.

Three conclusions in this session were drawn at eight runs and reversed on more
data — a spec-only "regression", C "making things worse", and the few-shot
"raising" the catch rate. Eight runs do not separate these variants; the arms
above are twenty-four for that reason.

#### `repeat`/`concurrency` omission under the category union
a03's omission rate, wallet-api on `claude-haiku-5-5`,
`scripts/measure_a03.py`. "Before" is the single wire model that asked for both
numbers on every scenario; "after" is the category union.

| Arm | | Valid sets | First attempt | `Field required` in | Cost / run |
|---|---|---|---|---|---|
| With a02's DomainModel | before | 6 / 8 | **0 / 8** | 8 / 8 | $0.0092 |
| With a02's DomainModel | after | **8 / 8** | **5 / 8** | 3 / 8 | **$0.0052** |
| Spec only | before | 8 / 8 | 4 / 8 | 4 / 8 | $0.0048 |
| Spec only | after | 15 / 16 | 8 / 16 | 7 / 16 | $0.0051 |

The union is a clear win on the path it was aimed at and neutral on the other.
The mechanism is visible in the cost: three branches each embed the scenario
core, so the tool schema grows from 2554 to 3869 input tokens (+51%), a fixed
charge on every call. The saving is the attempts not spent. The Manager path had
attempts to save and ends 43% cheaper; the spec-only path had few, so the larger
schema shows up as about 6% more per run. The spec-only arm is 16 runs because
the first 8 read 7/8 and 3/8 — a borderline draw that the second 8 (8/8, 5/8)
puts back at the rate before the change.

It reduces the omission rather than removing it: `Field required` still appears
in 3 of 8 Manager-path generations.

a03's eval does not separate the two, and the reason is worth recording. Two
runs on each side, bar 80%:

| | Run 1 | Run 2 | Pooled |
|---|---|---|---|
| Single wire model (`main`) | 90% | 70% | 16 / 20 |
| Category union | 80% | 70% | 15 / 20 |

`main` itself fails the bar in one run of two, and the dominant failure in all
four runs is a generation exhausting its four attempts — the same omission the
union is about. One case over 20 is not a difference at this sample size. The
useful finding is about the gate rather than the change: a single run of a03's
eval is not a reliable 80% check, because its floor moves with the omission rate.

Restoring the defaults was tried as a fix and reverted. Without them the model
fills 1 everywhere, the set-level check rejects the set, and it does not correct
when told: 3 of 6 generations exhausted four attempts on `no_race_or_replay`.
The required fields prevent the omission; the set-level check only detects it.

Dropping the Manager's project settings cut its eval's spend: 24,809 tokens and
$0.0033 before, 14,856 and $0.0019 after, at 12/12 both ways. One run each, and
the turn count moved too, so the proportion is not exact — but the input-token
drop is what removing a static block from context looks like.

## [0.5.0] - 2026-11-24
M2 — Domain Intelligence and the Manager; five agents end to end.

Gate G2: 8 of 9 checks pass, the ninth being this tag. a01 eval 100% (12/12),
a02 eval 83% (10/12), both over the 80% bar. One live `ecvt run --manager`
completes all four stages in order at a catch rate of 6/10.

M2-T2 (does a02's DomainModel raise the catch rate?) is **measured and
inconclusive**: over three runs a side, M1 read 5 / 5 / 7 and M2 read 5 / 7
with one run failing — the bands coincide and M2's higher median is an artefact
of having two completed runs rather than three. The clear difference is cost,
about 7× M1 per run. Separating the two needs 6–10 runs a side.

Known limitation: `ScenarioDraft` requires `repeat` and `concurrency` per
scenario by design, which at the default quota is 28 numbers the model must
state, and Haiku omits some often enough that roughly one generation in three
exhausts a03's four attempts. That makes a Manager run probabilistic — measured
at about 3 in 4 — and is the first thing to address in M3.

### Added
- `a02_domain_intelligence`: OpenAPI → `DomainModel` (entities, operations with
  idempotency / authorization / ownership verdicts, workflows, rules, gaps, glossary)
  or a structured `DeclineTask`. Operation inventory built in code; output validated
  against the spec (coverage, method/path, evidence pointers); up to two corrections,
  because the two validation layers are reported in sequence, not together.
- `a01_manager`: Agent SDK orchestrator — 7 intents, plan derived in code, stage
  preconditions, PreToolUse hook, pipeline state per run; `runners.py` wires a02/a03/a05/a06.
- `ecvt run --manager`: the run through the Manager; artifacts exported to the M1 files.
- a03 takes a02's rules, gaps and workflows as optional input (M2-T2).
- `scripts/n_run.py`: catch rate over N runs (min / median / max).
- Evals: a01 (12, stub stages, fault injection) and a02 (12) datasets and adapters.
- `gates/M2.yaml`; ADR 0010 (plugin slot is a string); `/test` and `/review` commands.

### Changed
- `ecvt.llm.structured_call`: several tools (`tool_choice: any`) and system blocks.
  A rejected attempt now stays in the conversation and the validator error comes
  back as its `tool_result`, so a correction edits the model's own object instead
  of regenerating it from nothing.
- Stage tool calls raise the CLI's 60s MCP ceiling (`MCP_TOOL_TIMEOUT`); a stage
  is a whole subagent run. A call cancelled anyway is recorded as failed and
  retryable rather than left `running`, which used to block the Manager's retry
  with `already_running`.
- A stage failure records the last validator error, not only the attempt count.
- `ecvt run --manager` refuses `--scenarios`, `--no-judge`, `--per-category`,
  `--timeout` and `--max-parallel` instead of accepting and ignoring them.
- Every entry point that needs a key reads `.env` (`ecvt.llm.load_env`); before,
  only the eval runner did, so `ecvt run` needed the key exported by hand.
- Eval results keep enough detail to name the rule or rubric clause that failed.
- `claude-agent-sdk` pinned to 0.2.187; `jsonschema` added.

## [0.3.0] - 2026-11-02
M1 — the Scenario → Execution → Evaluation chain, runnable in one command.

### Added
- `ecvt.schema`: `Scenario` / `ScenarioSet` over the 7 QE categories, with
  `setup` → `action` → `expectation` and read-only `probes`.
- `ecvt.openapi_reader`: `openapi.json` → a compact API digest (endpoints,
  body fields, parameter constraints) for the generator's prompt.
- `a03_scenario_generator`: forced-tool generation with a schema-bound retry
  loop and a per-category quota.
- `ecvt.execution`: async runner — placeholder binding, `save` capture,
  `repeat` × `concurrency`, probes after the action. Nothing raises; a
  received HTTP status is never retried (ADR 0006).
- `a06_evaluation`: rule checks plus an LLM judge, scored per dimension and
  combined, with bounded judge concurrency.
- `ecvt.cli`: `ecvt run --target …` runs the three stages and writes
  `run.json` with tokens, cost and timing.
- `ecvt.reporting`: catch rate against `ground_truth.yaml` with one-to-one
  attribution; trend and latest-run docs under `docs/09-evaluation/`.
- `ecvt.evals` + `scripts/eval_runner.py`: per-agent eval datasets scored by
  schema validity, keyword match, code check or LLM grader, against an 80%
  bar.
- `gates/M1.yaml` and `scripts/gate_check.py`: G1 as runnable checks.
- ADR 0005 (model routing) · 0006 (execution errors as data) · 0007 (demo
  target and ground-truth baseline) · 0008 (plan v7 build order) · 0009
  (subagents on the Messages API, Manager on the Agent SDK).

### Fixed
- Generator returned `scenarios` as a JSON string, costing a retry.
- Grader committed to a verdict before writing its reasoning, producing
  self-contradicting failures; `reason` now precedes the verdict.
- Generator left every scenario at `concurrency: 1, repeat: 1`, which put
  races and replays out of reach; the wire schema now requires both fields
  and the validator rejects a set that exercises neither.
- `pyproject.toml` declared no dependencies, so `pip install -e .` produced
  an environment where every async test errored. Runtime and dev
  dependencies are declared, `requirements.txt` installs them, and
  `conftest.py` names the cause when the async plugin is absent.

## [0.0.1] - 2026-10-23
### Added
- Initial repository scaffold (Repository Structure — FINAL, Mapping v3).
- Draft `CLAUDE.md` hierarchy (root + per-agent).
- Agent folders prefixed with Claude Project codes (01–09).
