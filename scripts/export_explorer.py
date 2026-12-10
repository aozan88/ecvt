"""Export the judge-graded runs behind the published figures to the static Run
Explorer (`landing/explorer/`, served on GitHub Pages; ROADMAP M5-T0b).

The twenty ECVT chain runs are the n = 20 of `docs/09-evaluation/baseline.md`
("ECVT at n = 20"): the M4-T6 baseline arm (5), the M4-T5 Haiku arm (5) and the
G4 chain runs (10). Each run is copied as recorded — scenarios, every request and
response, the rule and judge verdicts — and joined with the judge's grade, which
maps each failing scenario to a known defect or to none.

    python scripts/export_explorer.py            # needs the local artifacts/
    python scripts/export_explorer.py --check    # offline: data present and consistent
    python scripts/export_explorer.py --recount  # offline: the published totals, recounted

Nothing is re-run and no API is called. Only the target's own output is copied
(the demo wallet-api on localhost); host and port are stripped from URLs.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / "artifacts"
OUT = ROOT / "landing" / "explorer" / "data"
GROUND_TRUTH = ROOT / "examples" / "wallet-api" / "ground_truth.yaml"

MAX_TEXT = 2000  # characters of one response body kept
MAX_STEPS = 30  # requests kept per phase of one scenario


def _graded_runs() -> list[dict[str, Any]]:
    """The twenty runs, oldest set first, each with its run directory and grade."""
    runs: list[dict[str, Any]] = []
    summary = json.loads((ART / "baseline" / "summary.json").read_text())
    for r in summary["ecvt"]:
        runs.append({"set": "M4-T6 baseline", "dir": ART / "baseline" / "ecvt" / r["run"] / "ecvt",
                     "grade": r["grade"], "n": int(r["run"][3:])})  # fmt: skip
    for name, label in (
        ("matrix-claude-haiku-5-5", "M4-T5 Haiku arm"),
        ("gate-m4-chain", "Gate G4"),
    ):
        for r in json.loads((ART / "baseline" / f"regrade-{name}.json").read_text()):
            d = ROOT / r["run"]
            runs.append({"set": label, "dir": d, "grade": r["grade"], "n": int(d.name[3:])})
    order = ["M4-T6 baseline", "M4-T5 Haiku arm", "Gate G4"]
    return sorted(runs, key=lambda r: (order.index(r["set"]), r["n"]))


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


def _clip(value: Any) -> Any:
    text = json.dumps(value, ensure_ascii=False)
    return value if len(text) <= MAX_TEXT else text[:MAX_TEXT] + " … (cut)"


def _step(s: dict[str, Any]) -> dict[str, Any]:
    url = urlsplit(s.get("url") or "")
    return {
        "name": s.get("name"),
        "endpoint": s.get("endpoint"),
        "path": url.path + (f"?{url.query}" if url.query else ""),
        "request": _clip(s.get("request_body")),
        "status": s.get("status_code"),
        "response": _clip(s.get("response_json", s.get("response_text"))),
        "ms": round(s.get("elapsed_ms") or 0, 1),
        "outcome": s.get("outcome"),
        "error": s.get("error"),
    }


def _steps(items: list[dict[str, Any]] | None) -> dict[str, Any]:
    items = items or []
    return {"items": [_step(s) for s in items[:MAX_STEPS]], "total": len(items)}


def export_run(i: int, run: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    d: Path = run["dir"]
    meta = json.loads((d / "run.json").read_text())
    scenarios = _jsonl(d / "scenarios.jsonl")
    executions = {e["scenario_id"]: e for e in _jsonl(d / "executions.jsonl")}
    scores = _jsonl(d / "scores.jsonl")
    by_id = {s["scenario_id"]: s for s in scores}
    # The grade's rows index the failing scenarios in scores.jsonl order (baseline.py).
    failing = [s["scenario_id"] for s in scores if s["verdict"] == "fail"]
    grade = run["grade"]
    rows = {failing[r["index"]]: r for r in grade.get("rows", [])}
    if len(rows) != len(failing):
        raise SystemExit(f"{d}: {len(failing)} failing scenarios, {len(rows)} graded rows")

    out_scenarios = []
    for sc in scenarios:
        ex = executions.get(sc["id"], {})
        score = by_id.get(sc["id"], {})
        row = rows.get(sc["id"])
        out_scenarios.append({
            "id": sc["id"], "title": sc["title"], "category": sc["category"],
            "severity": sc.get("severity"), "rationale": sc.get("rationale"),
            "action": f'{sc["action"]["method"]} {sc["action"]["path"]}',
            "repeat": sc.get("repeat", 1), "concurrency": sc.get("concurrency", 1),
            "expectation": sc.get("expectation", {}),
            "outcome": ex.get("outcome"),
            "setup": _steps(ex.get("setup")), "actions": _steps(ex.get("actions")),
            "probes": _steps(ex.get("probes")),
            "verdict": score.get("verdict"), "summary": score.get("summary"),
            "dimensions": score.get("dimensions", []),
            "grade": None if row is None else {
                "defect": row["defect"], "plausible": row["plausible_issue"],
                "reason": row["reason"]},
        })  # fmt: skip

    usage = meta.get("usage", {})
    run_id = f"run-{i:02d}"
    head = {
        "id": run_id,
        "set": run["set"],
        "set_run": run["n"],
        "finished_at": meta.get("finished_at"),
        "elapsed_s": meta.get("elapsed_s"),
        "model": meta.get("model"),
        "scenarios": len(scenarios),
        "verdicts": meta.get("verdicts", {}),
        "cost_usd": usage.get("cost_usd"),
        "caught": grade["caught"],
        "plausible": grade["unattributed_plausible"],
        "false_positive": grade["false_positive"],
    }
    detail = {**head, "usage": usage, "scenarios": out_scenarios}
    return head, detail


def _opus_and_schemathesis() -> dict[str, Any]:
    summary = json.loads((ART / "baseline" / "summary.json").read_text())
    out = {}
    for arm, label in (("claude-code", "Claude Code + Opus"), ("schemathesis", "Schemathesis")):
        runs = [r for r in summary[arm] if r.get("grade")]
        out[arm] = {"label": label, "n": len(runs),
                    "caught": [r["grade"]["caught"] for r in runs],
                    "cost_usd": [r.get("cost_usd") for r in runs]}  # fmt: skip
    return out


def export() -> None:
    bugs = yaml.safe_load(GROUND_TRUTH.read_text())["bugs"]
    runs = _graded_runs()
    if len(runs) != 20:
        raise SystemExit(f"expected the 20 graded chain runs, found {len(runs)}")
    (OUT / "run").mkdir(parents=True, exist_ok=True)
    heads = []
    for i, run in enumerate(runs, 1):
        head, detail = export_run(i, run)
        heads.append(head)
        (OUT / "run" / f"{head['id']}.json").write_text(
            json.dumps(detail, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8"
        )
    caught = [len(h["caught"]) for h in heads]
    index = {
        "generated_from": "artifacts/ (local), graded by scripts/baseline.py --regrade",
        "target": "examples/wallet-api",
        "defects": [
            {k: b[k] for k in ("id", "endpoint", "category", "description", "expected", "actual")}
            for b in bugs
        ],
        "runs": heads,
        "totals": {
            "runs": len(heads),
            "caught_min": min(caught),
            "caught_median": statistics.median(caught),
            "caught_max": max(caught),
            "caught_mean": round(statistics.mean(caught), 1),
            "scenarios": sum(h["scenarios"] for h in heads),
            "findings": sum(h["verdicts"].get("fail", 0) for h in heads),
            "plausible": sum(h["plausible"] for h in heads),
            "false_positive": sum(h["false_positive"] for h in heads),
            "cost_mean_usd": round(statistics.mean(h["cost_usd"] for h in heads), 4),
        },
        "comparison": _opus_and_schemathesis(),
    }
    (OUT / "index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    t = index["totals"]
    print(f"{t['runs']} runs · caught {t['caught_min']}/{t['caught_median']}/{t['caught_max']} · "
          f"{t['scenarios']} scenarios · {t['findings']} findings · FP {t['false_positive']}")  # fmt: skip


def recount() -> dict[str, Any]:
    """The totals the landing page and README quote, counted again from the published
    run records ($0): scenarios, findings (failing scenarios), and how the judge graded
    each finding — a known defect, a plausible issue outside the list, or a false positive."""
    index = json.loads((OUT / "index.json").read_text())
    caught, scenarios, findings, plausible, false_positive = [], 0, 0, 0, 0
    for head in index["runs"]:
        detail = json.loads((OUT / "run" / f"{head['id']}.json").read_text())
        fails = [s for s in detail["scenarios"] if s["verdict"] == "fail"]
        unlisted = [s["grade"] for s in fails if s["grade"] and s["grade"]["defect"] == "none"]
        scenarios += len(detail["scenarios"])
        findings += len(fails)
        plausible += sum(1 for g in unlisted if g["plausible"])
        false_positive += sum(1 for g in unlisted if not g["plausible"])
        caught.append(len({s["grade"]["defect"] for s in fails if s["grade"]} - {"none"}))
    return {
        "runs": len(caught),
        "caught_min": min(caught),
        "caught_median": statistics.median(caught),
        "caught_max": max(caught),
        "scenarios": scenarios,
        "findings": findings,
        "plausible": plausible,
        "false_positive": false_positive,
    }


def print_recount() -> int:
    t = recount()
    print(f"{t['runs']} runs · caught {t['caught_min']}/{t['caught_median']}/{t['caught_max']} · "
          f"{t['scenarios']} scenarios · {t['findings']} findings · "
          f"{t['plausible']} plausible outside the list · {t['false_positive']} false positive(s)")  # fmt: skip
    return 0


def check() -> int:
    """Offline: the published data is present, complete and consistent."""
    index = json.loads((OUT / "index.json").read_text())
    problems = []
    published = index["totals"]
    for key, value in recount().items():
        if published.get(key) != value:
            problems.append(f"totals: {key} is {published.get(key)}, the run records count {value}")
    for head in index["runs"]:
        detail = json.loads((OUT / "run" / f"{head['id']}.json").read_text())
        fails = [s for s in detail["scenarios"] if s["verdict"] == "fail"]
        if any(s["grade"] is None for s in fails):
            problems.append(f"{head['id']}: a failing scenario has no grade")
        graded = {s["grade"]["defect"] for s in fails} - {"none"}
        if graded != set(head["caught"]):
            problems.append(f"{head['id']}: caught {head['caught']} != graded {sorted(graded)}")
        if "localhost" in json.dumps(detail):
            problems.append(f"{head['id']}: a URL still names localhost")
    for p in problems:
        print(p)
    print("ok" if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="validate the exported data only")
    parser.add_argument("--recount", action="store_true",
                        help="recount the published totals from the run records ($0)")  # fmt: skip
    args = parser.parse_args()
    sys.exit(check() if args.check else print_recount() if args.recount else export())
