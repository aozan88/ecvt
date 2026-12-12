# Spend caps: one run, one day (M8-T10)

Paid model calls are off by default for the measurement scripts and the page (ADR 0031).
A command you run yourself (`ecvt run`, `ecvt impact`, a PR comment) can spend. A spend
cap bounds that per project. When a cap is reached, the model is turned off for the
rest of the command, and everything that needs no model goes on.

```yaml
# ecvt.yaml
budget:
  run_max_usd: 0.50    # one command
  day_max_usd: 5.00    # every command of this project on one UTC day
  ledger: .ecvt/budget-ledger.jsonl   # optional; default runs/budget-ledger.jsonl
```

`--max-usd` on `ecvt run`, `impact`, `change`, `graph` and `regression` sets the run cap.
When `ecvt.yaml` sets one too, the lower cap applies. `ecvt pr prepare --max-usd`
(the action's `max-usd`, default $0.25) caps a PR comment the same way.

## What counts

What counts is every model call that `run.json` `model_usage.cost_usd` counts, failed
attempts included (M8-T7). A call starts only while both caps still have room, so a
command can go over its cap by at most the one call already under way. `--max-usd 0`
sends nothing at all.

The day's spend comes from a ledger with one line per command: `{date, project, usd}`,
amounts only. For a private project, point `budget.ledger` outside the repository, as
for `knowledge.path`.

## What goes on without the model

| Command | With the model off |
|---|---|
| `ecvt impact` | The walk and the contract rules decide. `impact.json` `model_error` says the model is off. A config or rule change the model would have linked stays in `unreached`. |
| `ecvt run`: evaluation | Deterministic checks score as before. The judge dimension is `inconclusive`. |
| `ecvt run`: generation | It needs the model. The run stops with "scenario generation failed: … model off". |
| `ecvt run --manager` | The a01 SDK session's own cap (`--max-budget`) is lowered to the room left. |

Reaching a cap is a `budget` event in the run's `audit.jsonl` (the reason, the spend, the
caps). `run.json` gains `budget`: the caps, `spent_usd`, `day_spent_usd` and
`model_off`.
