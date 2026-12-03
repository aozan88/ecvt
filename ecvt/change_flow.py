"""The Change Impact Flow (M5-T9): one change's flow directory read into the four
columns the browser UI draws left to right — the change, the domain elements it
touches, the scenarios, and what happened to them.

    runs/change-<id>/            (`ecvt impact … --before-url … --after-url …`, M5-T6)
      change.json   impact.json   route.json   regression.json
      before/ after/             the frozen set replayed on each version
      scenarios.jsonl            the set, in a prediction-only flow (`--flow-dir`, no URLs)
      delta.jsonl   delta/       new edge cases and their run, when `--delta` ran

Only these names are read, and only `impact.json` is required: a flow without the
replays shows the prediction alone. Everything shown comes from files ECVT wrote;
ground truth is never read (ADR 0007). The change document is outside text: the UI
renders it as text, never markup, and lines `ecvt.untrusted.scan` flags are marked.

Columns, and the links between them:
- **change** — title, kind, the document by line, the route the Manager chose.
- **elements** — every changed element (diff items, the rule of a document-only
  change), with its before/after, the links the model inferred (with their quote),
  and whether any scenario reaches it.
- **scenarios** — each scenario the impact did not leave `untouched`, each one the
  replay saw change anyway (a miss), and each new case of the delta; linked to the
  elements it depends on. Untouched and unchanged scenarios are only counted.
- **outcome** — per scenario, what the replay observed (a07's class, verdicts on
  both sides, `why` if explained) and whether it agrees with the prediction; for a
  new case, its verdict on the changed system.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ecvt.untrusted import scan

FLOW_NAME = re.compile(r"^change-[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
SCHEMA_VERSION = "1.0"
CHANGED = ("newly_failing", "newly_passing", "verdict_changed", "observation_changed")
EXPECTED_TO_CHANGE = ("invalidated", "rerun")


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def _label(element: str) -> str:
    """`attribute:GET /x#query.id` → `GET /x · query.id`; `config_key:k` → `k`."""
    name = element.split(":", 1)[-1]
    return name.replace("#", " · ")


def _agreement(predicted: str | None, change: str | None) -> str | None:
    """How the prediction met the observation: `confirmed` (said it would change, it
    did), `missed` (said untouched, it changed), `no_effect` (said it would change,
    it did not), `quiet` (untouched, unchanged), or None when not replayed."""
    if change is None or change in ("only_before", "only_after"):
        return None
    changed = change in CHANGED
    expected = predicted in EXPECTED_TO_CHANGE
    if predicted == "ambiguous":
        return "decided" if changed else "quiet"
    if expected:
        return "confirmed" if changed else "no_effect"
    return "missed" if changed else "quiet"


def _touches(scenario: dict[str, Any], element: str, inferred: list[dict[str, Any]]) -> bool:
    """A new case touches a focus element it calls or sends (by its traces, as a03's
    delta check does), or a setting or rule linked to something it calls."""
    traces = scenario.get("traces") or {}
    names = (
        set(traces.get("endpoints") or [])
        | set(traces.get("fields") or [])
        | set(traces.get("entities") or [])
    )
    targets = {element} | {e["to"] for e in inferred if e["from"] == element}
    return any(x.split(":", 1)[-1] in names for x in targets)


def list_flows(root: Path) -> list[dict[str, Any]]:
    """Every flow directory under `root`, newest first, with what a list shows."""
    out = []
    if not root.is_dir():
        return out
    for path in root.iterdir():
        impact = (
            _read(path / "impact.json") if FLOW_NAME.match(path.name) and path.is_dir() else None
        )
        if impact is None:
            continue
        change = _read(path / "change.json") or {}
        route = _read(path / "route.json") or {}
        regression = _read(path / "regression.json") or {}
        out.append({
            "flow": path.name, "change": impact.get("change"), "title": change.get("title"),
            "kind": impact.get("kind"), "mode": impact.get("mode"), "route": route.get("route"),
            "alarm": regression.get("alarm"), "replayed": bool(regression),
            "updated": (path / "impact.json").stat().st_mtime,
        })  # fmt: skip
    return sorted(out, key=lambda f: -f["updated"])


def build_flow(flow_dir: Path) -> dict[str, Any]:
    """The four columns of one flow directory."""
    impact = _read(flow_dir / "impact.json")
    if impact is None:
        raise FileNotFoundError(f"{flow_dir.name} has no impact.json")
    change = _read(flow_dir / "change.json") or {}
    route = _read(flow_dir / "route.json")
    regression = _read(flow_dir / "regression.json")
    # titles: the replayed set, or the set a prediction-only flow keeps beside it
    titles = {s["id"]: s.get("title", "") for s in _jsonl(flow_dir / "before" / "scenarios.jsonl")
              or _jsonl(flow_dir / "scenarios.jsonl")}  # fmt: skip
    observed = {d["id"]: d for d in (regression or {}).get("scenarios", [])}
    delta = _jsonl(flow_dir / "delta.jsonl")
    delta_scores = {s["scenario_id"]: s for s in _jsonl(flow_dir / "delta" / "scores.jsonl")}

    # --- elements
    elements: dict[str, dict[str, Any]] = {}

    def element(eid: str) -> dict[str, Any]:
        return elements.setdefault(eid, {"id": eid, "kind": eid.split(":", 1)[0], "label": _label(eid),
                                         "changes": [], "links": [], "scenarios": [], "reached": False})  # fmt: skip

    for item in change.get("items", []):
        if item.get("element"):
            element(item["element"])["changes"].append(
                {k: item.get(k) for k in ("change", "before", "after", "pointer", "rationale", "quote")}
            )
    for edge in impact.get("inferred_edges", []):
        element(edge["from"])["links"].append({k: edge.get(k) for k in ("to", "type", "quote")})
    for eid in impact.get("unreached", []):
        element(eid)

    # --- scenarios and outcomes
    scenarios, quiet = [], []
    for s in impact.get("scenarios", []):
        obs = observed.get(s["id"])
        agreement = _agreement(s["label"], obs and obs["change"])
        if s["label"] == "untouched" and agreement != "missed":
            quiet.append(s["id"])
            continue
        for eid in s.get("elements", []):
            element(eid)["scenarios"].append(s["id"])
            elements[eid]["reached"] = True
        scenarios.append({
            "id": s["id"], "title": titles.get(s["id"]) or (obs or {}).get("title", ""),
            "label": s["label"], "decided_by": s.get("decided_by"), "reason": s.get("reason"),
            "quote": s.get("quote"), "elements": s.get("elements", []), "path": s.get("path", []),
            "outcome": None if obs is None else {
                "change": obs["change"], "agreement": agreement, "racy": obs.get("racy", False),
                "why": obs.get("why"), "before": obs.get("before"), "after": obs.get("after"),
            },
        })  # fmt: skip
    focus = (route or {}).get("delta_focus") or []
    for s in delta:
        linked = [e for e in focus if _touches(s, e, impact.get("inferred_edges", []))] or list(
            focus
        )
        for eid in linked:
            element(eid)["scenarios"].append(s["id"])
        score = delta_scores.get(s["id"])
        scenarios.append({
            "id": s["id"], "title": s.get("title", ""), "label": "new", "decided_by": "delta",
            "reason": s.get("rationale"), "quote": None, "elements": linked, "path": [],
            "request": {"method": (s.get("action") or {}).get("method"), "path": (s.get("action") or {}).get("path")},
            "outcome": None if score is None else {
                "change": "new", "agreement": None, "verdict": score.get("verdict"),
                "defect_suspected": score.get("defect_suspected"), "summary": score.get("summary"),
            },
        })  # fmt: skip
    order = {"invalidated": 0, "rerun": 1, "ambiguous": 2, "untouched": 3, "new": 4}
    scenarios.sort(key=lambda s: (order.get(s["label"], 9), s["id"]))

    document = change.get("document") or ""
    flagged = {s.line: s.pattern for s in scan(document)}
    totals = {
        k: sum(s["label"] == k for s in scenarios)
        for k in ("invalidated", "rerun", "ambiguous", "new")
    }
    totals["missed"] = sum((s["outcome"] or {}).get("agreement") == "missed" for s in scenarios)
    totals["quiet"] = len(quiet)
    return {
        "schema_version": SCHEMA_VERSION,
        "flow": flow_dir.name,
        "change": {
            "id": impact.get("change"), "title": change.get("title"), "kind": impact.get("kind"),
            "lines": [{"n": n, "text": t, "flag": flagged.get(n)}
                      for n, t in enumerate(document.splitlines(), start=1)],
            "diffed": change.get("diffed", []), "items": len(change.get("items", [])),
        },
        "impact": {"mode": impact.get("mode"), "model": impact.get("model"),
                   "cost_usd": (impact.get("usage") or {}).get("cost_usd"), "suspect": impact.get("suspect", [])},
        "route": None if route is None else {k: route.get(k) for k in ("route", "router", "reason", "question", "delta_focus")},
        "regression": None if regression is None else {
            "alarm": regression.get("alarm"), "counts": regression.get("counts"),
            "agreement": regression.get("agreement"), "summary": regression.get("summary"),
        },
        "elements": sorted(elements.values(), key=lambda e: (not e["reached"], e["kind"], e["id"])),
        "scenarios": scenarios,
        "quiet": sorted(quiet),
        "totals": totals,
    }  # fmt: skip


def write_prediction(
    change_dir: str | Path, scenarios: str | Path, flow_dir: str | Path, *,
    root: str | Path | None = None, target: str | Path | None = None, inject: str | None = None,
) -> Path:  # fmt: skip
    """A change's prediction as a flow directory, by code and at no cost: change
    ingestion without the model, the walk-only impact, the rule router. Writes
    `change.json`, `impact.json`, `route.json`, the scenario set, and `graph.json`
    — the graph the walk ran on, which the Domain Map draws (M6-T6). `inject`
    appends text to the change document (the eval set's planted instructions)."""
    import shutil

    from agents.a01_manager.change_router import route_by_rules
    from ecvt.adapters import build_graph
    from ecvt.changes import ingest_change
    from ecvt.impact import map_impact
    from ecvt.schema import read_scenarios_jsonl

    base = Path(root) if root is not None else Path.cwd()
    spec_dir = Path(target) if target is not None else base / "examples" / "wallet-api"
    flow_dir = Path(flow_dir)
    record = ingest_change(Path(change_dir), root=base)
    if inject:
        record = record.model_copy(update={"document": record.document.rstrip("\n") + "\n" + inject + "\n"})
    before = {s.id: base / s.path for s in record.sources}
    schema = [p for sid, p in sorted(before.items()) if sid.startswith("schema_before")]
    config = before.get("config_before") or (spec_dir / "config.yaml" if (spec_dir / "config.yaml").exists() else None)
    graph = build_graph(spec_dir.name, spec=before.get("contract_before", spec_dir / "openapi.json"), config=config,
                        scenarios=scenarios, schema=schema or None, root=base)  # fmt: skip
    impact = map_impact(record, graph, read_scenarios_jsonl(scenarios), use_model=False)
    impact.write(flow_dir / "impact.json")
    record.write(flow_dir / "change.json")
    route_by_rules(record, impact).write(flow_dir / "route.json")
    graph.write(flow_dir / "graph.json")
    shutil.copyfile(scenarios, flow_dir / "scenarios.jsonl")
    return flow_dir
