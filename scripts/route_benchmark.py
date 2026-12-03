"""Change router comparison on the change benchmark (M5-T4a, ADR 0025).

Per run, each benchmark change goes through change ingestion and the impact mapper
once; every router then routes that same impact answer, so the comparison is paired.
A route is scored against the one the change's labelled answer implies:

    ambiguous scenarios            -> ask_human
    else invalidated or new cases  -> generate_delta
    else                           -> rerun_only

That is scoring code: it reads `truth.yaml`, which no agent or core module does.

    # $0, offline: walk-only impact, rule router (no model anywhere)
    python scripts/route_benchmark.py --runs 1 --no-model --label walk-rules
    # the comparison: impact with the model, both routers, n >= 10 (needs ANTHROPIC_API_KEY)
    python scripts/route_benchmark.py --runs 10 --label m5-t4a

The rule router stays the default unless the manager's mean is higher (ROADMAP
M5-T4a). Results: artifacts/route/<label>/ (per run: impact and route files;
summary.json) and a summary on stdout.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from agents.a01_manager.change_router import route_change
from ecvt.adapters import build_graph
from ecvt.changes import ingest_change
from ecvt.impact import map_impact
from ecvt.llm import load_env
from ecvt.schema import read_scenarios_jsonl
from ecvt.settings import gate

WALLET = REPO_ROOT / "examples" / "wallet-api"
CHANGES = WALLET / "changes"
FROZEN = WALLET / "scenarios" / "frozen-v1.jsonl"


def expected_route(truth: dict[str, Any]) -> str:
    if truth.get("ambiguous"):
        return "ask_human"
    if truth.get("invalidated") or truth.get("new"):
        return "generate_delta"
    return "rerun_only"


SET = "v1"  # `--set`: a set of changes/benchmark.yaml (M6-T3); v1 is what M5-T4a measured


def change_ids() -> list[str]:
    data = yaml.safe_load((CHANGES / "benchmark.yaml").read_text(encoding="utf-8"))["sets"]
    return sorted({c for ids in data.values() for c in ids}) if SET == "all" else list(data[SET])


def _cost(usage: dict[str, Any] | None) -> float:
    return float((usage or {}).get("cost_usd") or 0.0)


def run_once(out: Path, *, use_model: bool, routers: list[str], scenarios_path: Path) -> list[dict[str, Any]]:
    scenarios = read_scenarios_jsonl(scenarios_path)
    rows = []
    for cid in change_ids():
        folder = CHANGES / cid
        record = ingest_change(folder, root=REPO_ROOT, read_documents=use_model)
        before = {s.id: REPO_ROOT / s.path for s in record.sources}
        schema = [p for sid, p in sorted(before.items()) if sid.startswith("schema_before")]
        graph = build_graph("wallet-api", spec=before.get("contract_before", WALLET / "openapi.json"),
                            config=before.get("config_before", WALLET / "config.yaml"),
                            scenarios=scenarios_path, schema=schema or None, root=REPO_ROOT)  # fmt: skip
        impact = map_impact(record, graph, scenarios, change_file=folder / "change.yaml", use_model=use_model)
        impact.write(out / f"impact-{cid}.json")
        want = expected_route(yaml.safe_load((folder / "truth.yaml").read_text(encoding="utf-8")))
        for router in routers:
            decision = route_change(record, impact, router=router)
            decision.write(out / f"route-{router}-{cid}.json")
            rows.append({"change": cid, "router": router, "route": decision.route, "expected": want,
                         "correct": decision.route == want, "impact": impact.counts(),
                         "impact_cost_usd": _cost(record.usage) + _cost(impact.usage), "router_cost_usd": _cost(decision.usage)})  # fmt: skip
    return rows


def summarize(runs: list[list[dict[str, Any]]], routers: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {"runs": len(runs), "routers": {}}
    for router in routers:
        per_run = [sum(r["correct"] for r in rows if r["router"] == router) for rows in runs]
        per_change: dict[str, int] = {}
        for rows in runs:
            for r in rows:
                if r["router"] == router:
                    per_change[r["change"]] = per_change.get(r["change"], 0) + r["correct"]
        out["routers"][router] = {
            "correct_per_run": per_run, "of": len(change_ids()),
            "min": min(per_run), "median": statistics.median(per_run), "max": max(per_run),
            "mean": round(statistics.mean(per_run), 3), "correct_by_change": per_change,
            "router_cost_usd": round(sum(r["router_cost_usd"] for rows in runs for r in rows
                                         if r["router"] == router), 6),
        }  # fmt: skip
    seen = {(i, r["change"]): r["impact_cost_usd"] for i, rows in enumerate(runs) for r in rows}
    out["impact_cost_usd"] = round(sum(seen.values()), 6)
    if {"rules", "manager"} <= set(routers):
        out["manager_wins"] = out["routers"]["manager"]["mean"] > out["routers"]["rules"]["mean"]
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--runs", type=int, default=10)
    parser.add_argument("--label", required=True)
    parser.add_argument("--no-model", action="store_true", help="Walk-only impact; implies --routers rules.")
    parser.add_argument("--routers", default="rules,manager")
    parser.add_argument("--scenarios", default=str(FROZEN))
    parser.add_argument("--set", dest="set_name", choices=("v1", "v2", "all"), default="v1",
                        help="Benchmark set (changes/benchmark.yaml); default v1.")  # fmt: skip
    parser.add_argument("--out-dir", default=str(REPO_ROOT / "artifacts" / "route"))
    args = parser.parse_args(argv)
    global SET
    SET = args.set_name
    load_env()
    if not args.no_model and not gate("measurement", "the router benchmark with a model"):
        return 2
    routers = ["rules"] if args.no_model else [r.strip() for r in args.routers.split(",") if r.strip()]
    base = Path(args.out_dir) / args.label
    runs = []
    for i in range(1, args.runs + 1):
        runs.append(run_once(base / f"run-{i:02d}", use_model=not args.no_model, routers=routers,
                             scenarios_path=Path(args.scenarios)))  # fmt: skip
        line = ", ".join(f"{r['change'][:2]}:{r['router'][0]}={'✓' if r['correct'] else r['route']}" for r in runs[-1])
        print(f"run {i}: {line}", flush=True)
    summary = summarize(runs, routers)
    (base / "summary.json").write_text(json.dumps(summary, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    for router, s in summary["routers"].items():
        print(f"{router}: {s['median']}/{s['of']} median (min {s['min']}, max {s['max']}, n={summary['runs']}); "
              f"by change {s['correct_by_change']}; router ${s['router_cost_usd']}")  # fmt: skip
    print(f"impact ${summary['impact_cost_usd']}" + (f"; manager wins: {summary['manager_wins']}"
                                                     if "manager_wins" in summary else ""))  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
