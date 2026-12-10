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
  python scripts/private_replay.py MANIFEST --knowledge REPLAY --rates k.json         # $0, M7-T2

Selection is `invalidated` + `rerun`, as in the change benchmark. Results go to
`--out` (default: `replay/` beside the manifest), never inside this repository.

`--knowledge REPLAY` is a09 time-ordered (ADR 0044), over the answers of an earlier
`--model` run kept in REPLAY (its `run-N/<change>/impact.json`). The changes are sorted
by commit date; the older half (rounded up) is train, the rest test. A test change
learns only from train changes made before it, and from their fix commits dated before
it: the scenarios those fixes reach are what "changed", the truth is never read. The
hints are applied to the test changes' model answers, paired with the same answers
unhinted. Only `KNOWLEDGE_KEYS` leave the private side (gate G7-2c,
`ECVT_PRIVATE_KNOWLEDGE`).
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
KNOWLEDGE_KEYS = ("n_train", "n_test", "runs", "off", "on", "hint_precision", "cost_usd")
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


def fix_walk(m: dict[str, Any], change: dict[str, Any], fixes: list[str], tmp: Path,
             graph: Any = None) -> tuple[list[str], list[str]]:  # fmt: skip
    """The methods `fixes` changed, and the scenarios a walk from them reaches in the
    graph just after the change (`graph`, built when not given)."""
    from ecvt.code_changes import changed_methods

    code = m["services"][change["service"]]["code"]
    graph = graph if graph is not None else graph_at(m, change["service"], change["commit"], tmp)
    fixed: list[str] = []
    for fix in fixes:
        items, _ = changed_methods(m["repo"], fix, code)
        fixed += [i.element for i in items]
    starts = sorted({e for e in fixed if e in graph.nodes})
    reached = graph.dependents(starts)
    return sorted(set(fixed)), sorted(n.split(":", 1)[1] for n in reached if n.startswith("scenario:"))


def suggest(m: dict[str, Any], tmp: Path) -> dict[str, Any]:
    """Per change: the methods its fix commits changed, and the scenarios a walk from
    them reaches, in the graph just after the change. A suggestion to label from, not
    a truth: confirm or correct every scenario."""
    from ecvt.code_changes import git

    out: dict[str, Any] = {}
    for change in m["changes"]:
        fixes = change.get("fixes") or []
        fixed, reached = fix_walk(m, change, fixes, tmp)
        notes = [f"{fix[:8]} {git(m['repo'], 'log', '-1', '--format=%s', fix).strip()}" for fix in fixes]
        out[change["id"]] = {
            "service": change["service"],
            "commit": change["commit"],
            "fixes": notes,
            "fix_methods": fixed,
            "suggested": reached,
        }
    return out


# ------------------------------------------------------------------ knowledge (ADR 0044)


def commit_time(repo: Path, rev: str) -> int:
    """The commit's date (committer, Unix seconds)."""
    out = subprocess.run(["git", "-C", str(repo), "log", "-1", "--format=%ct", rev],
                         capture_output=True, text=True, check=True).stdout  # fmt: skip
    return int(out.strip())


def time_split(m: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Changes by commit date: the older half (rounded up) is train, the rest test."""
    ordered = sorted(m["changes"], key=lambda c: (commit_time(m["repo"], c["commit"]), c["id"]))
    n_train = (len(ordered) + 1) // 2
    return ordered[:n_train], ordered[n_train:]


def without_truth(change: dict[str, Any]) -> dict[str, Any]:
    """What Knowledge may see of a change: everything but its labels."""
    return {k: v for k, v in change.items() if k != "truth"}


def _expectations(m: dict[str, Any], service: str) -> dict[str, str]:
    from agents.a09_knowledge.agent import expectation
    from ecvt.schema import read_scenarios_jsonl

    return {s.id: expectation(s.expectation.expected_status)
            for s in read_scenarios_jsonl(m["services"][service]["scenarios"])}  # fmt: skip


def learn_before(m: dict[str, Any], train: list[dict[str, Any]], at: int, run_dir: Path, tmp: Path,
                 cache: dict[Any, Any]) -> Any:  # fmt: skip
    """What a09 knows at time `at`: each train change made before it, its impact as this
    run mapped it ("seen": the scenarios the walk reached), and the scenarios its fix
    commits dated before `at` reach ("changed"). The truth is never read: `train` is
    given without it."""
    from agents.a09_knowledge.agent import Knowledge

    knowledge = Knowledge()
    for change in train:
        assert "truth" not in change, "Knowledge never reads the truth (ADR 0044)"
        if commit_time(m["repo"], change["commit"]) >= at:
            continue
        fixes = [f for f in change.get("fixes") or [] if commit_time(m["repo"], f) < at]
        flow = run_dir / change["id"]
        if not fixes or not ((flow / "impact.json").is_file() and (flow / "record.json").is_file()):
            continue
        key = (change["id"], tuple(fixes))
        if key not in cache:
            graph_key = ("graph", change["id"])
            if graph_key not in cache:
                cache[graph_key] = graph_at(m, change["service"], change["commit"], tmp)
            cache[key] = set(fix_walk(m, change, fixes, tmp, graph=cache[graph_key])[1])
        impact = json.loads((flow / "impact.json").read_text(encoding="utf-8"))
        observed = {"scenarios": [{"id": e["id"], "change": "changed" if e["id"] in cache[key] else "unchanged"}
                                  for e in impact.get("scenarios") or []]}  # fmt: skip
        record = json.loads((flow / "record.json").read_text(encoding="utf-8"))
        if knowledge.observe(record, impact, observed, _expectations(m, change["service"])):
            knowledge.sources.append(change["id"])
    return knowledge


def _spread(values: list[float | None]) -> dict[str, float] | None:
    got = sorted(v for v in values if v is not None)
    if not got:
        return None
    mid = len(got) // 2
    median = got[mid] if len(got) % 2 else (got[mid - 1] + got[mid]) / 2
    return {"median": round(median, 3), "min": round(got[0], 3), "max": round(got[-1], 3)}


def _ratio(x: int, y: int) -> float | None:
    return round(x / y, 3) if y else None


def knowledge_replay(m: dict[str, Any], replay_dir: Path, out: Path, tmp: Path) -> dict[str, Any]:
    """Hints off and on over the same model answers, test changes only (ADR 0044).
    Learning sees the changes without their truth; only the scoring reads it."""
    from agents.a09_knowledge.agent import MIN_CHANGES, apply_hints, item_changes
    from ecvt.impact import ImpactRecord

    truth = {c["id"]: c.get("truth") for c in m["changes"]}
    blind = {**m, "changes": [without_truth(c) for c in m["changes"]]}
    train, test = time_split(blind)
    runs = sorted((p for p in replay_dir.glob("run-*")
                   if all((p / c["id"] / "impact.json").is_file() for c in test)),
                  key=lambda p: int(p.name.split("-")[1]))  # fmt: skip
    if not runs:
        raise SystemExit(f"{replay_dir}: no run has every test change's impact.json; run --model first")
    cache: dict[Any, Any] = {}
    rows = []
    for run_dir in runs:
        counts = {side: {"tp": 0, "fp": 0, "fn": 0} for side in ("off", "on")}
        right = wrong = hinted_n = 0
        hintable: set[str] = set()
        for change in test:
            at = commit_time(m["repo"], change["commit"])
            knowledge = learn_before(blind, train, at, run_dir, tmp, cache)
            hintable |= {s for s, by in knowledge.signatures.items() if len(by) >= MIN_CHANGES}
            flow = run_dir / change["id"]
            impact = ImpactRecord.model_validate_json((flow / "impact.json").read_text(encoding="utf-8"))
            off = set(selection(impact))
            record = json.loads((flow / "record.json").read_text(encoding="utf-8"))
            apply_hints(impact, item_changes(record), _expectations(m, change["service"]), knowledge,
                        source=",".join(knowledge.sources))  # fmt: skip
            on = set(selection(impact))
            hinted = {e.id for e in impact.scenarios if e.decided_by == "hint"}
            dest = out / run_dir.name / change["id"]
            knowledge.write(dest / "knowledge.json")
            impact.write(dest / "impact.json")
            hinted_n += len(hinted)
            want = truth[change["id"]]
            if want is None:  # unlabelled: hinted, not scored
                continue
            want = set(want)
            right, wrong = right + len(hinted & want), wrong + len(hinted - want)
            for side, got in (("off", off), ("on", on)):
                k = counts[side]
                k["tp"], k["fp"], k["fn"] = k["tp"] + len(got & want), k["fp"] + len(got - want), k["fn"] + len(want - got)
        rows.append({"counts": counts, "right": right, "wrong": wrong, "hinted": hinted_n,
                     "hintable": len(hintable)})  # fmt: skip
        print(f"{run_dir.name}: {hinted_n} hinted, {len(hintable)} hintable signatures")

    def side(name: str) -> dict[str, Any]:
        return {m_: _spread([_ratio(r["counts"][name]["tp"], r["counts"][name]["tp"] + r["counts"][name][x])
                             for r in rows]) for m_, x in (("precision", "fp"), ("recall", "fn"))}  # fmt: skip

    result = {
        "n_train": len(train), "n_test": len(test), "runs": len(rows), "off": side("off"),
        "on": {**side("on"), "hinted_per_run": _spread([float(r["hinted"]) for r in rows]),
               "hintable": _spread([float(r["hintable"]) for r in rows])},
        "hint_precision": _ratio(sum(r["right"] for r in rows), sum(r["right"] + r["wrong"] for r in rows)),
        "cost_usd": 0.0,
    }  # fmt: skip
    assert set(result) == set(KNOWLEDGE_KEYS)
    return result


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
    parser.add_argument(
        "--knowledge", type=Path, metavar="REPLAY",
        help="a09 time-ordered over the answers of a --model run kept in REPLAY ($0, ADR 0044).",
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
    if args.knowledge and (args.model or args.suggest):
        parser.error("--knowledge reads an earlier --model run: give neither --model nor --suggest")
    m = load_manifest(args.manifest)
    if args.knowledge:
        out = outside_repo(args.out or args.manifest.parent / "knowledge")
        rates_file = outside_repo(args.rates) if args.rates else None
        with tempfile.TemporaryDirectory() as tmp_dir:
            result = knowledge_replay(m, args.knowledge.resolve(), out, Path(tmp_dir))
        out.mkdir(parents=True, exist_ok=True)
        (out / "knowledge-rates.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
        if rates_file:
            rates_file.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
        print(json.dumps(result))
        return 0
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
