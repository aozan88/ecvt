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
    # the comparison: impact with the model, rules and rules+check, n >= 10 (needs ANTHROPIC_API_KEY)
    python scripts/route_benchmark.py --runs 10 --label m7-t0 --set all

Routers (ADR 0043): `rules` (code, $0) and `rules+check` (the rules with one open-case
call, capped by router.max_usd), beside a constant `always_generate_delta` that scores
every change whose label expects new cases (no labelled change expects rerun_only).
`check_wins` only when rules+check beats both. M7-T0 compared a model router
(`manager`), which tied the constant and was removed. Results: artifacts/route/<label>/ (per run: impact and route files;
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
from ecvt.adapters import graph_before
from ecvt.changes import ingest_change
from ecvt.impact import map_impact
from ecvt.llm import StructuredCallError, load_env
from ecvt.schema import read_scenarios_jsonl
from ecvt.settings import gate, load_settings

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


def _sets() -> dict[str, list[str]]:
    return yaml.safe_load((CHANGES / "benchmark.yaml").read_text(encoding="utf-8"))["sets"]


def change_ids() -> list[str]:
    data = _sets()
    return sorted({c for ids in data.values() for c in ids}) if SET == "all" else list(data[SET])


FAILED: list[dict[str, Any]] = []  # changes whose ingestion failed: out of that run for every router
CONSTANT = "always_generate_delta"  # no labelled change expects rerun_only (Project 01, 2026-12-08)


def _cost(usage: dict[str, Any] | None) -> float:
    return float((usage or {}).get("cost_usd") or 0.0)


def run_once(out: Path, *, use_model: bool, routers: list[str], scenarios_path: Path) -> list[dict[str, Any]]:
    scenarios = read_scenarios_jsonl(scenarios_path)
    rows = []
    for cid in change_ids():
        folder = CHANGES / cid
        try:
            record = ingest_change(folder, root=REPO_ROOT, read_documents=use_model)
        except StructuredCallError as exc:  # M7-B: one failed read stopped the whole benchmark
            FAILED.append({"run": out.name, "change": cid, "error": exc.explain("ingest"),
                           "cost_usd": _cost(exc.usage.as_dict())})  # fmt: skip
            print(f"{out.name} {cid}: ingestion failed, left out of this run for every router", flush=True)
            continue
        graph = graph_before(record, spec=WALLET / "openapi.json", scenarios=scenarios_path, root=REPO_ROOT)
        impact = map_impact(record, graph, scenarios, change_file=folder / "change.yaml", use_model=use_model)
        impact.write(out / f"impact-{cid}.json")
        want = expected_route(yaml.safe_load((folder / "truth.yaml").read_text(encoding="utf-8")))
        for router in routers:
            decision = route_change(record, impact, router=router, scenarios=scenarios,
                                    max_usd=float(load_settings()["router"]["max_usd"]))  # fmt: skip
            decision.write(out / f"route-{router}-{cid}.json")
            rows.append({"change": cid, "router": router, "route": decision.route, "expected": want,
                         "correct": decision.route == want, "impact": impact.counts(),
                         "impact_cost_usd": _cost(record.usage) + _cost(impact.usage), "router_cost_usd": _cost(decision.usage)})  # fmt: skip
    return rows


def _with_constant(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The free baseline: the same changes routed `generate_delta` every time."""
    changes = {r["change"]: r for r in rows}
    return rows + [{**r, "router": CONSTANT, "route": "generate_delta", "router_cost_usd": 0.0,
                    "correct": r.get("expected") == "generate_delta"} for r in changes.values()]  # fmt: skip


def _score(runs: list[list[dict[str, Any]]], router: str) -> dict[str, Any]:
    mine = [[r for r in rows if r["router"] == router] for rows in runs]
    per_run = [sum(r["correct"] for r in rows) for rows in mine]
    per_change: dict[str, int] = {}
    by_expected: dict[str, list[int]] = {}
    for rows in mine:
        for r in rows:
            per_change[r["change"]] = per_change.get(r["change"], 0) + r["correct"]
            hit = by_expected.setdefault(r.get("expected", "?"), [0, 0])
            hit[0], hit[1] = hit[0] + r["correct"], hit[1] + 1
    return {
        "correct_per_run": per_run, "of": max((len(rows) for rows in mine), default=0),
        "min": min(per_run), "median": statistics.median(per_run), "max": max(per_run),
        "mean": round(statistics.mean(per_run), 3), "correct_by_change": per_change,
        "by_expected": dict(sorted(by_expected.items())),
        "router_cost_usd": round(sum(r["router_cost_usd"] for rows in mine for r in rows), 6),
    }  # fmt: skip


def summarize(runs: list[list[dict[str, Any]]], routers: list[str]) -> dict[str, Any]:
    """Each router per run, the constant baseline beside them, and per class: c3 is the
    one change that expects ask_human, so a router that never asks still scores high."""
    runs = [_with_constant(rows) for rows in runs]
    names = [*routers, CONSTANT]
    out: dict[str, Any] = {"runs": len(runs), "routers": {r: _score(runs, r) for r in names}}
    if SET == "all":
        out["by_set"] = {
            name: {r: _score([[x for x in rows if x["change"] in ids] for rows in runs], r) for r in names}
            for name, ids in _sets().items()
        }  # fmt: skip
    seen = {(i, r["change"]): r["impact_cost_usd"] for i, rows in enumerate(runs) for r in rows}
    out["impact_cost_usd"] = round(sum(seen.values()) + sum(f["cost_usd"] for f in FAILED), 6)
    out["ingestion_failed"] = list(FAILED)
    if {"rules", "rules+check"} <= set(routers):
        mean = {r: out["routers"][r]["mean"] for r in names}
        out["check_wins"] = mean["rules+check"] > mean["rules"] and mean["rules+check"] > mean[CONSTANT]
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--runs", type=int, default=10)
    parser.add_argument("--label", required=True)
    parser.add_argument("--no-model", action="store_true", help="Walk-only impact; implies --routers rules.")
    parser.add_argument("--routers", default="rules,rules+check")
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
              f"by expected route {s['by_expected']}; router ${s['router_cost_usd']}")  # fmt: skip
    for name, routers_in_set in summary.get("by_set", {}).items():
        print(f"  {name}: " + "; ".join(f"{r} {s['median']}/{s['of']}" for r, s in routers_in_set.items()))
    print(f"(on this benchmark's {len(change_ids())} changes; n covers run-to-run variance, not the "
          "small, unbalanced set of changes)")  # fmt: skip
    if FAILED:
        print(f"ingestion failed {len(FAILED)}x (left out of those runs): "
              + ", ".join(f"{f['run']}/{f['change'][:2]}" for f in FAILED))  # fmt: skip
    print(f"impact ${summary['impact_cost_usd']}" + (f"; rules+check wins: {summary['check_wins']}"
                                                     if "check_wins" in summary else ""))  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
