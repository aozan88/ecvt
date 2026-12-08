#!/usr/bin/env python3
"""Replay a private system's real code changes through `ecvt impact` (M6-T4, ADR 0038, 0040).

A manifest outside this repository names the system's git checkout, its services
(each a contract, code folders and a scenario set), and the changes to replay. For
each change its service before it is read (`base`, default the commit's parent,
exported with `git archive`), the commit becomes a change record
(`ecvt.code_changes`), and `map_impact` selects scenarios; the truth is the
scenarios a correct answer selects. Only aggregate rates
leave the private side (gate G6-2, `ECVT_PRIVATE_REPLAY`):

  {n_changes, runs, selected_precision, selected_recall, catch_rate, cost_usd}

Manifest (YAML; paths relative to the manifest's folder):

  repo: ../ikys                    # the system's git checkout
  services:
    bordro:
      contract: bordro-swagger.json   # the service's OpenAPI
      code: [Services/Bordro]         # C# folders inside `repo`
      scenarios: bordro.jsonl
  changes:
    - id: ch1
      service: bordro              # may be left out when there is one service
      commit: 264fe721
      base: 3174a757               # optional: a change made in several commits
      fixes: [612bae7b, 4d31dbc4]  # later commits that fixed what it broke
      truth: [sc-03, sc-07]        # absent until labelled; such a change is not scored

A single service may also be given as top-level `contract`, `code`, `scenarios`.

  python scripts/private_replay.py MANIFEST --suggest    # $0: what the fixes reach, to label
  python scripts/private_replay.py MANIFEST              # $0: the walk, no model
  python scripts/private_replay.py MANIFEST --model --runs 3 --rates rates.json   # paid
  python scripts/private_replay.py MANIFEST --model --hybrid --runs 10                # paid, M7-T1b

Selection is `invalidated` + `rerun`, as in the change benchmark. Results go to
`--out` (default: `replay/` beside the manifest), never inside this repository.
"""

from __future__ import annotations

import argparse
import io
import json
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

RATE_KEYS = ("n_changes", "runs", "selected_precision", "selected_recall", "catch_rate", "cost_usd")
SELECTED = ("invalidated", "rerun")


def load_manifest(path: Path) -> dict[str, Any]:
    # every scalar a string: an unquoted commit like 46630823 or 12e45678 is not a number
    data = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader) or {}
    if "services" not in data and all(k in data for k in ("contract", "code", "scenarios")):
        data["services"] = {"default": {k: data.pop(k) for k in ("contract", "code", "scenarios")}}
    missing = [k for k in ("repo", "services", "changes") if k not in data]
    missing += [f"services.{n}.{k}" for n, svc in (data.get("services") or {}).items()
                for k in ("contract", "code", "scenarios") if k not in svc]  # fmt: skip
    if missing:
        raise SystemExit(f"{path}: manifest lacks {', '.join(missing)}")
    base = path.parent
    data["repo"] = (base / data["repo"]).resolve()
    for svc in data["services"].values():
        svc["contract"] = (base / svc["contract"]).resolve()
        svc["scenarios"] = (base / svc["scenarios"]).resolve()
    only = next(iter(data["services"])) if len(data["services"]) == 1 else None
    for change in data["changes"]:
        change.setdefault("service", only)
        if change["service"] not in data["services"]:
            raise SystemExit(f"{path}: change {change['id']} names no service of the manifest")
    ids = [c["id"] for c in data["changes"]]
    if len(ids) != len(set(ids)):
        raise SystemExit(f"{path}: change ids repeat")
    return data


def outside_repo(path: Path) -> Path:
    """Refuse a results folder inside this repository: what it holds is private."""
    path = path.resolve()
    if path.is_relative_to(REPO_ROOT):
        raise SystemExit(
            f"{path} is inside the ECVT repository; replay results stay outside it (ADR 0038)"
        )
    return path


def export_tree(repo: Path, rev: str, paths: list[str], dest: Path) -> Path:
    """The code folders as they were at `rev`, read-only from git (no checkout)."""
    data = subprocess.run(["git", "-C", str(repo), "archive", "--format=tar", rev, "--", *paths],
                          capture_output=True, check=True).stdout  # fmt: skip
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        tar.extractall(dest, filter="data")
    return dest


def graph_at(m: dict[str, Any], service: str, rev: str, tmp: Path):
    from ecvt.adapters import build_graph

    svc = m["services"][service]
    dest = tmp / service / rev.replace("/", "_").replace("^", "-parent")
    tree = export_tree(m["repo"], rev, svc["code"], dest)
    return build_graph(service, spec=svc["contract"], code=[tree / p for p in svc["code"]],
                       scenarios=svc["scenarios"], root=tree)  # fmt: skip


def selection(impact) -> list[str]:
    return sorted(s.id for s in impact.scenarios if s.label in SELECTED)


def replay_change(m: dict[str, Any], change: dict[str, Any], *, use_model: bool, tmp: Path,
                  client: Any = None, how: str = "model") -> dict[str, Any]:  # fmt: skip
    from ecvt.code_changes import code_record
    from ecvt.impact import map_impact
    from ecvt.schema import read_scenarios_jsonl

    svc = m["services"][change["service"]]
    base = change.get("base")
    record = code_record(m["repo"], change["commit"], paths=svc["code"], id=change["id"], base=base)
    graph = graph_at(m, change["service"], base or f"{change['commit']}^", tmp)
    impact = map_impact(record, graph, read_scenarios_jsonl(svc["scenarios"]), use_model=use_model,
                        client=client, selection=how)  # fmt: skip
    return {"record": record, "impact": impact, "selected": selection(impact),
            "cost_usd": float((impact.usage or {}).get("cost_usd") or 0.0)}  # fmt: skip


def rates(
    answers: list[dict[str, Any]], changes: list[dict[str, Any]], runs: int
) -> dict[str, Any]:
    """Pooled selection precision and recall over the labelled changes."""
    replayed = {a["change"] for a in answers}
    truth = {
        c["id"]: set(c["truth"])
        for c in changes
        if c.get("truth") is not None and c["id"] in replayed
    }
    tp = fp = fn = 0
    for a in answers:
        if a["change"] in truth:
            got, want = set(a["selected"]), truth[a["change"]]
            tp, fp, fn = tp + len(got & want), fp + len(got - want), fn + len(want - got)

    def ratio(x: int, y: int) -> float | None:
        return round(x / y, 3) if y else None

    out = {"n_changes": len(truth), "runs": runs, "selected_precision": ratio(tp, tp + fp),
           "selected_recall": ratio(tp, tp + fn), "catch_rate": None,
           "cost_usd": round(sum(a["cost_usd"] for a in answers), 4)}  # fmt: skip
    assert set(out) == set(RATE_KEYS)
    return out


def suggest(m: dict[str, Any], tmp: Path) -> dict[str, Any]:
    """Per change: the methods its fix commits changed, and the scenarios a walk from
    them reaches, in the graph just after the change. A suggestion to label from, not
    a truth: confirm or correct every scenario."""
    from ecvt.code_changes import changed_methods, git

    out: dict[str, Any] = {}
    for change in m["changes"]:
        code = m["services"][change["service"]]["code"]
        graph = graph_at(m, change["service"], change["commit"], tmp)
        fixed, notes = [], []
        for fix in change.get("fixes") or []:
            items, _ = changed_methods(m["repo"], fix, code)
            fixed += [i.element for i in items]
            notes.append(f"{fix[:8]} {git(m['repo'], 'log', '-1', '--format=%s', fix).strip()}")
        starts = sorted({e for e in fixed if e in graph.nodes})
        reached = graph.dependents(starts)
        out[change["id"]] = {
            "service": change["service"],
            "commit": change["commit"],
            "fixes": notes,
            "fix_methods": sorted(set(fixed)),
            "suggested": sorted(n.split(":", 1)[1] for n in reached if n.startswith("scenario:")),
        }
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("manifest", type=Path)
    parser.add_argument(
        "--suggest", action="store_true", help="Write what each change's fixes reach ($0)."
    )
    parser.add_argument(
        "--model", action="store_true", help="Classify with the model (paid; spend.measurement)."
    )
    parser.add_argument(
        "--hybrid", action="store_true", help="With --model: the model only filters the walk's candidates (M7-T1b)."
    )
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--only", nargs="*", help="Change ids to replay (default: all).")
    parser.add_argument(
        "--out", type=Path, help="Results folder (default: replay/ beside the manifest)."
    )
    parser.add_argument("--rates", type=Path, help="Also write the aggregate rates here (G6-2).")
    args = parser.parse_args(argv)

    if args.hybrid and not args.model:
        parser.error("--hybrid filters with the model: give --model too")
    m = load_manifest(args.manifest)
    out = outside_repo(args.out or args.manifest.parent / "replay")
    if args.only:
        m["changes"] = [c for c in m["changes"] if c["id"] in set(args.only)]
    client = None
    if args.model:
        from ecvt.llm import load_env
        from ecvt.settings import gate, measurement

        load_env()
        if not gate("measurement", "the private replay with --model"):
            return 2
        ceiling = float(measurement("max_usd"))
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp = Path(tmp_dir)
        if args.suggest:
            data = suggest(m, tmp)
            out.mkdir(parents=True, exist_ok=True)
            (out / "suggest.yaml").write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
                                              encoding="utf-8")  # fmt: skip
            for cid, s in data.items():
                print(
                    f"{cid}: fixes change {len(s['fix_methods'])} methods; they reach {len(s['suggested'])} scenarios"
                )
            print(f"wrote {out / 'suggest.yaml'}")
            return 0
        answers, spent = [], 0.0
        todo = [(run, change) for run in range(1, args.runs + 1) for change in m["changes"]]
        for run, change in todo:
            if args.model and spent >= ceiling:
                print(f"stopped: ${spent:.2f} spent, measurement.max_usd is ${ceiling:.2f}")
                break
            r = replay_change(
                m, change, use_model=args.model, tmp=tmp / f"run-{run}", client=client,
                how="hybrid" if args.hybrid else "model",
            )
            spent += r["cost_usd"]
            where = out / f"run-{run}" / change["id"]
            r["record"].write(where / "record.json")
            r["impact"].write(where / "impact.json")
            answer = {"change": change["id"], "run": run, "selected": r["selected"], "cost_usd": r["cost_usd"],
                      "mode": r["impact"].mode}  # fmt: skip
            (where / "answer.json").write_text(
                json.dumps(answer, indent=1) + "\n", encoding="utf-8"
            )
            answers.append(answer)
            print(f"run {run} {change['id']}: {len(r['record'].items)} methods changed, "
                  f"{len(r['selected'])} scenarios selected, ${r['cost_usd']:.3f}")  # fmt: skip
    result = rates(answers, m["changes"], args.runs)
    (out / "rates.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    if args.rates:
        args.rates.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
