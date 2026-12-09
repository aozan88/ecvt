# IKYS change replay — aggregate rates (M6-T4, ADR 0038, ADR 0040)

> Measured 2026-12-07. Only aggregate rates leave the private side
> (`ikys-replay-rates.json`, gate G6-2). Contracts, scenarios, labels and outputs stay in
> the replay session's working folder and were handed to the owner as files. Nothing was
> changed in the IKYS repository.

## Method

- **Changes.** 7 real changes from the IKYS git history, each with the later commits that
  fixed what it broke: 5 in the payroll service (tax brackets, cumulative minimum wage,
  income-tax exemption, net-to-gross, social security ceiling), 2 in the personnel service
  (leave information, total work days). Each change is replayed from its own parent, or
  from a named base when it spans several commits.
- **Contracts.** Each service's OpenAPI, exported locally from the current code
  (payroll 199 operations, personnel 331), with no database and no host.
- **Scenarios.** a03 (`claude-haiku-5-5`) wrote two sets per service and they were
  merged: a *breadth* set from the whole contract (3 per category) and a *focus* set from
  the operations a walk reaches from the changed and fixing methods (payroll 6 operations,
  2 per category; personnel 2 operations, 1 per category). Payroll 35, personnel 28.
  The focus set sits close to the changed code by construction. Scenarios are generated,
  never run.
- **Truth.** A scenario is labelled if its *action* reaches a changed method, minus
  requests the change cannot affect because they are refused first (invalid input,
  another person's record). Drafted from the graph's reach and confirmed by the owner
  as a first pass (2026-12-07). One change (total work days) has an empty truth: no scenario calls the
  operation it changes.
- **Arms.** The walk (`private_replay.py`, $0) and the impact mapper with the model
  (`--model --runs 3`). Selection = `invalidated` + `rerun`, pooled over the 7 changes.

## Result

<!-- reproduce: python scripts/reproduce.py ikys-replay -->

| arm | n changes | runs | selection P | selection R | cost |
|---|---|---|---|---|---|
| walk | 7 | 1 | 0.379 | 1.0 | $0 |
| ECVT (impact + model) | 7 | 3 | **0.582** | **0.707** | $0.061 (3 runs) |

Scenario generation cost $0.090 more, once.

By scenario set (labels and selections restricted to the set; pooled over changes and runs):

| arm | focus set P | focus set R | breadth set P | breadth set R |
|---|---|---|---|---|
| walk | 0.369 | 1.0 | 1.0 | 1.0 |
| ECVT (impact + model) | 0.568 | 0.694 | 1.0 | 1.0 |

The focus set holds 24 of the 25 labels, so its recall is the ceiling of what these
scenarios can show. The breadth set holds one label, so its rates rest on that one
scenario and say little.

## Findings

- **The walk's recall is 1.0 by construction.** The truth was drafted from the same
  graph's reach, so the walk cannot miss. Its precision (0.379) is the useful number: it
  also selects every scenario that only *sets up* through a changed operation.
- **The model trades recall for precision.** It drops most setup-only selections
  (P 0.379 → 0.582) and loses recall in two changes. On the net-to-gross change it
  selects no labelled scenario in any run, and on the social security ceiling change it
  keeps 2 of 6. The other changes it gets whole or nearly whole.
- **Breadth vs focus.** Of 91 model selections over 3 runs, 3 came from the breadth
  set and 88 from the focus set; the walk picked one breadth scenario. Without the focus
  set, these changes would have had almost nothing to select.
- **A change no scenario reaches.** The total-work-days change touches an operation no
  scenario calls; both arms correctly select nothing. The commit recorded as its fix
  touches the leave-information code instead, the same code another change's fix
  touches. A scenario set can only catch what it exercises.
- **Catch rate** is not measured: the scenarios are not run against the system.
