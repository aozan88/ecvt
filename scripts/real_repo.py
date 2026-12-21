#!/usr/bin/env python3
"""A second real repository, measured on its own tests (M8-T12, ADR 0054).

Everything private lives in a working folder outside this repository and outside the
checkout, beside a small manifest (`real-repo.yaml`):

    config: ecvt.yaml            # written by `ecvt init <checkout> --out ecvt.yaml`
                                 # (its contract may be a file outside the checkout, e.g. an
                                 # OpenAPI exported from the running service: then it is
                                 # fixed for every change, and contract diffs are not seen)
    code: [../checkout/src]      # C# code folders (optional), relative to this file
    rev: <sha>                   # the tip the change rule starts from, pinned
    n: 5                         # how many changes the rule picks (ADR 0054: >= 5)
    labels: labels.yaml          # method B (optional): blind owner labels

The steps, in order (each writes beside the manifest):

    python scripts/real_repo.py MANIFEST --select              # changes.yaml, label-sheet.md ($0)
    python scripts/real_repo.py MANIFEST --runs 1              # walk arm ($0)
    python scripts/real_repo.py MANIFEST --model --runs 10     # model arm (spend.measurement)
    python scripts/real_repo.py MANIFEST --score --rates real-repo-rates.json

A later round re-runs the same locked changes, e.g. after a fix found by looking at the
first result, without touching the first runs (`real-repo/rounds/NAME/`):

    python scripts/real_repo.py MANIFEST --round after-fix --runs 1
    python scripts/real_repo.py MANIFEST --round after-fix --model --runs 10
    python scripts/real_repo.py MANIFEST --round after-fix --score --rates real-repo-rates-after-fix.json

`--select` applies the rule before any run: the newest `n` non-merge commits up to
`rev` that touch the contract, a settings file, a schema file or a code folder of the
`ecvt.yaml` repo source, skipping pure renames. It never rewrites a different list.

Truth (ADR 0054): method A is the existing test files a change (and its `fixes`)
modifies, from git: added files and whitespace-only edits are left out. Method B is
`labels.yaml`, `<change id>: [test files]`, for a change with no A truth and a contract,
settings or schema side. The first run writes `truth.lock.json` (the sha256 of the
change list and the label file, and the A truth) before any ECVT call; every later
run and the score refuse files whose hash differs.

Prediction: the test files of the impact's `tests.affected`, over the change's typed
records (contract / settings / schema diff, and the C# methods it changes). The unit
is the test file. The model arm adds the model's link step and a02's test links, under
the sources' `send_to_model`; hybrid only filters scenarios, so it is not an arm here.
Each model prediction records what a02's step did, as counts and failure kinds
(`test_link`); the score counts the predictions where it failed (`link_errors`).
Only `--rates` (aggregate, fixed keys) may leave the working folder.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

ARMS = ("walk", "model")
SIDES = ("contract", "config", "schema", "code")
RATE_KEYS = ("round", "unit", "contract", "n_changes", "n_method_a", "n_method_b", "n_unscored", "kinds", "rule", "arms")
ARM_KEYS = ("runs", "precision", "recall", "precision_a", "recall_a", "precision_b", "recall_b",
            "coverage_gap", "unlinked_share", "errors", "link_errors", "link_error_kinds", "cost_usd",
            "cost_per_run_usd")  # fmt: skip
RULE = ("the newest n non-merge commits up to rev touching the contract, settings, schema or code "
        "of the repo source; pure renames skipped; chosen before any run, none dropped after")  # fmt: skip


# ------------------------------------------------------------------ git


def git(top: Path, *args: str, check: bool = True) -> str:
    done = subprocess.run(["git", "-C", str(top), *args], capture_output=True, text=True, check=False)
    if check and done.returncode:
        raise SystemExit(f"git {' '.join(args[:2])}: {done.stderr.strip()[:300]}")
    return done.stdout


def exists_at(top: Path, rev: str, path: str) -> bool:
    return subprocess.run(["git", "-C", str(top), "cat-file", "-e", f"{rev}:{path}"],
                          capture_output=True, check=False).returncode == 0  # fmt: skip


def show(top: Path, rev: str, path: str) -> bytes | None:
    done = subprocess.run(["git", "-C", str(top), "show", f"{rev}:{path}"], capture_output=True, check=False)
    return done.stdout if done.returncode == 0 else None


def export(top: Path, rev: str, paths: list[str], dest: Path) -> Path:
    """The paths as they were at `rev`, read from git (the checkout is never touched)."""
    dest.mkdir(parents=True, exist_ok=True)
    paths = [p for p in paths if exists_at(top, rev, p)]
    if paths:
        data = subprocess.run(["git", "-C", str(top), "archive", "--format=tar", rev, "--", *paths],
                              capture_output=True, check=True).stdout  # fmt: skip
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            tar.extractall(dest, filter="data")
    return dest


def sha256(path: Path | None) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path is not None and path.is_file() else None


# ------------------------------------------------------------------ the manifest


def _outside(path: Path, top: Path | None = None) -> Path:
    path = path.resolve()
    if path.is_relative_to(REPO_ROOT):
        raise SystemExit(f"{path} is inside the ECVT repository; the measurement stays outside it (ADR 0054)")
    if top is not None and path.is_relative_to(top):
        raise SystemExit(f"{path} is inside the measured checkout; nothing is written there (ADR 0054)")
    return path


def load(manifest: Path) -> dict[str, Any]:
    """The manifest, with the `ecvt.yaml` repo source's watched paths relative to the
    checkout's git root (`top`)."""
    from ecvt import sources

    manifest = manifest.resolve()
    data = yaml.load(manifest.read_text(encoding="utf-8"), Loader=yaml.BaseLoader) or {}  # commits stay strings
    if "config" not in data:
        raise SystemExit(f"{manifest}: the manifest names no `config` (the ecvt.yaml)")
    work = manifest.parent
    project = sources.load(work / data["config"])
    repos = [s for s in project.of_type("repo") if s.contract and s.path]
    if len(repos) != 1:
        raise SystemExit(f"{data['config']}: needs exactly one local repo source with a `contract`")
    repo = repos[0]
    folder = project.path(repo).resolve()
    top = Path(git(folder, "rev-parse", "--show-toplevel").strip()).resolve()
    _outside(work, top)

    def rel(path: Path) -> str:
        try:
            return path.resolve().relative_to(top).as_posix()
        except ValueError:
            raise SystemExit(f"{path} is outside the checkout {top.name}") from None

    spec = project.path(repo, repo.contract).resolve()
    if not spec.is_file():
        raise SystemExit(f"{data['config']}: no contract file at {spec}")
    inside = spec.is_relative_to(top)  # versioned with the code, or one fixed export
    watched = {
        "contract": [rel(spec)] if inside else [],
        "config": [rel(project.path(repo, c)) for c in repo.config],
        "schema": [rel(p) for db in project.of_type("db") for p in project.schema_files(db)],
        "code": [rel(work / c) for c in data.get("code") or []],
    }
    from ecvt import egress

    policy, ids = egress.policy_of(project)
    return {"file": manifest, "work": work, "top": top, "project": project.name, "watched": watched,
            "tests": [rel(project.path(repo, t)) for t in repo.tests], "contract_file": None if inside else spec, "rev": data.get("rev") or "HEAD",
            "n": int(data.get("n") or 5), "policy": policy, "policy_sources": ids,
            "labels": work / data["labels"] if data.get("labels") else None,
            "changes_file": work / "changes.yaml", "out": work / "real-repo", "round": None,
            "runs_dir": work / "real-repo"}  # fmt: skip


# ------------------------------------------------------------------ select (before any run)


def touched(m: dict[str, Any], commit: str, base: str) -> list[str]:
    """The sides a commit touches, or [] when it only renames watched files."""
    sides = []
    for side in SIDES:
        paths = m["watched"][side]
        if not paths:
            continue
        lines = git(m["top"], "diff", "--name-status", "-M", base, commit, "--", *paths).splitlines()
        codes = [line.split("\t", 1)[0] for line in lines if line.strip()]
        if codes and not all(c == "R100" for c in codes):
            sides.append(side)
    return sides


def select(m: dict[str, Any]) -> list[dict[str, Any]]:
    if not m["tests"]:
        raise SystemExit("the rule needs a service with tests: the repo source lists no `tests`")
    every = [p for side in SIDES for p in m["watched"][side]]
    found = []
    for commit in git(m["top"], "log", "--no-merges", "--format=%H", m["rev"], "--", *every).split():
        parents = git(m["top"], "rev-list", "--parents", "-n", "1", commit).split()[1:]
        if len(parents) != 1:
            continue
        sides = touched(m, commit, parents[0])
        if sides:
            found.append({"commit": commit, "base": parents[0], "sides": sides, "fixes": []})
        if len(found) == m["n"]:
            break
    for i, change in enumerate(found, 1):
        change["id"] = f"c{i:02d}"
    return [{"id": c["id"], **{k: v for k, v in c.items() if k != "id"}} for c in found]


def test_files(m: dict[str, Any], rev: str, tmp: Path) -> list[str]:
    """The test files the test adapter reads at `rev` (paths relative to the checkout)."""
    from ecvt.adapters.tests import discover

    tree = export(m["top"], rev, m["tests"], tmp / f"tests-{rev[:12]}")
    present = [tree / t for t in m["tests"] if (tree / t).exists()]
    found, _ = discover(present, tree) if present else ([], [])
    return sorted({t.name.split("::", 1)[0] for t in found})


def truth_a(m: dict[str, Any], change: dict[str, Any], known: list[str]) -> list[str]:
    """Existing test files the change and its fixes modify, whitespace-only edits left out."""
    out: set[str] = set()
    for commit in [change["commit"], *(change.get("fixes") or [])]:
        parent = f"{commit}^"
        for line in git(m["top"], "diff", "--name-status", "--no-renames", parent, commit, "--",
                        *m["tests"]).splitlines():  # fmt: skip
            status, _, path = line.partition("\t")
            if status != "M" or path not in known:
                continue
            if subprocess.run(["git", "-C", str(m["top"]), "diff", "-w", "--quiet", parent, commit, "--", path],
                              check=False).returncode == 0:  # fmt: skip
                continue  # whitespace only
            out.add(path)
    return sorted(out)


def run_select(m: dict[str, Any]) -> int:
    changes = select(m)
    text = "# Chosen by rule before any run (ADR 0054). Add fix commits under `fixes`; drop nothing.\n" + \
        yaml.safe_dump({"rule": RULE, "rev": m["rev"], "n": m["n"], "changes": changes}, sort_keys=False)
    path = m["changes_file"]
    if path.is_file():
        kept = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader) or {}
        if [c["commit"] for c in kept.get("changes") or []] != [c["commit"] for c in changes]:
            raise SystemExit(f"{path} exists with another list; the rule's list is not rewritten")
        print(f"{path}: unchanged ({len(changes)} changes)")
        return 0
    path.write_text(text, encoding="utf-8")
    with tempfile.TemporaryDirectory() as tmp:
        sheet = ["# Label sheet (method B, ADR 0054)", "",
                 "Label each change below from its diff and this test list only, before the first run.",
                 "Write `labels.yaml` as `<id>: [test files the change should affect]` (`[]` for none).", ""]  # fmt: skip
        for c in changes:
            known = test_files(m, c["base"], Path(tmp))
            if truth_a(m, c, known) or not set(c["sides"]) - {"code"}:
                continue
            sheet += [f"## {c['id']} ({', '.join(c['sides'])})", "",
                      f"    git -C {m['top']} show {c['commit'][:12]}", "", "Tests:", ""]  # fmt: skip
            sheet += [f"- {t}" for t in known] + [""]
        (m["work"] / "label-sheet.md").write_text("\n".join(sheet), encoding="utf-8")
    print(f"{path}: {len(changes)} change(s); label-sheet.md lists the ones method B needs")
    return 0


# ------------------------------------------------------------------ the lock


def read_changes(m: dict[str, Any]) -> list[dict[str, Any]]:
    if not m["changes_file"].is_file():
        raise SystemExit(f"{m['changes_file']}: run --select first")
    data = yaml.load(m["changes_file"].read_text(encoding="utf-8"), Loader=yaml.BaseLoader) or {}
    changes = data.get("changes") or []
    for c in changes:
        c["fixes"] = list(c.get("fixes") or [])
    return changes


def read_labels(m: dict[str, Any]) -> dict[str, list[str]]:
    if m["labels"] is None or not m["labels"].is_file():
        return {}
    data = yaml.load(m["labels"].read_text(encoding="utf-8"), Loader=yaml.BaseLoader) or {}
    return {str(k): sorted({str(t).removeprefix("test:").split("::", 1)[0] for t in v or []}) for k, v in data.items()}


def lock(m: dict[str, Any], changes: list[dict[str, Any]]) -> dict[str, Any]:
    """Write the truth lock before the first ECVT call, or check the files against it."""
    path = m["out"] / "truth.lock.json"
    now = {"changes_sha256": sha256(m["changes_file"]), "labels_sha256": sha256(m["labels"]),
           "contract_sha256": sha256(m["contract_file"])}  # a fixed contract may not change between arms
    if path.is_file():
        held = json.loads(path.read_text(encoding="utf-8"))
        if held.get("contract_sha256") != now["contract_sha256"]:
            raise SystemExit("the fixed contract changed after the first run; every arm reads the same one")
        if held["changes_sha256"] != now["changes_sha256"]:
            raise SystemExit("changes.yaml changed after the first run; the list is fixed (ADR 0054)")
        if now["labels_sha256"] is not None and held["labels_sha256"] is None:
            raise SystemExit("the label file was written after the first run; it cannot be used (ADR 0054)")
        if now["labels_sha256"] not in (None, held["labels_sha256"]):
            raise SystemExit("the label file differs from the one hashed before the first run (ADR 0054)")
        return held
    truth: dict[str, Any] = {}
    with tempfile.TemporaryDirectory() as tmp:
        for c in changes:
            known = test_files(m, c["base"], Path(tmp))
            truth[c["id"]] = {"a": truth_a(m, c, known), "b_allowed": bool(set(c["sides"]) - {"code"}),
                              "n_tests": len(known)}  # fmt: skip
    held = {**now, "truth": truth}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(held, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"{path}: truth locked (labels {'hashed' if now['labels_sha256'] else 'absent'})")
    return held


# ------------------------------------------------------------------ one change


def change_folder(m: dict[str, Any], change: dict[str, Any], dest: Path) -> Path | None:
    """The change's contract / settings / schema diff as a change folder, or None."""
    data: dict[str, Any] = {"id": change["id"], "title": change["id"], "document": change.get("message") or ""}
    base, commit = change["base"], change["commit"]
    for side, kind in (("contract", "api"), ("config", "config")):
        for path in m["watched"][side][:1]:
            before, after = show(m["top"], base, path), show(m["top"], commit, path)
            if before is None or after is None or before == after:
                continue
            for label, blob in (("before", before), ("after", after)):
                (dest / label / Path(path).name).parent.mkdir(parents=True, exist_ok=True)
                (dest / label / Path(path).name).write_bytes(blob)
            data[side] = {"before": f"before/{Path(path).name}", "after": f"after/{Path(path).name}"}
            data.setdefault("kind", kind)
    block: dict[str, list[str]] = {"before": [], "after": []}
    differ = False
    for i, path in enumerate(m["watched"]["schema"]):
        for label, rev in (("before", base), ("after", commit)):
            blob = show(m["top"], rev, path)
            if blob is not None:
                name = f"{label}/schema/{i:03d}-{Path(path).name}"
                (dest / name).parent.mkdir(parents=True, exist_ok=True)
                (dest / name).write_bytes(blob)
                block[label].append(name)
        differ = differ or show(m["top"], base, path) != show(m["top"], commit, path)
    if differ and block["before"]:
        data["schema"] = block
        data.setdefault("kind", "schema")
    if "kind" not in data:
        return None
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "change.yaml").write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return dest


def base_graph(m: dict[str, Any], change: dict[str, Any], tree: Path, *, link_tests: bool,
               client: Any = None) -> tuple[Any, float, dict[str, Any] | None]:  # fmt: skip
    """The system before the change, its tests in it; with `link_tests`, a02's links too,
    and what that step did (counts; None when it did not run)."""
    from ecvt.adapters import build_graph

    w = m["watched"]
    export(m["top"], change["base"], [*w["contract"], *w["config"], *w["schema"], *w["code"], *m["tests"]], tree)

    def present(paths: list[str]) -> list[Path]:
        return [tree / p for p in paths if (tree / p).exists()]

    contract = tree / w["contract"][0] if w["contract"] else m["contract_file"]
    if not contract.is_file():
        raise ValueError("no contract at the change's base")

    def build(links: list | None) -> Any:
        return build_graph(m["project"], spec=contract, config=(present(w["config"]) or [None])[0],
                           schema=present(w["schema"]) or None, code=present(w["code"]) or None,
                           tests=present(m["tests"]) or None, test_links=links, root=tree)  # fmt: skip

    graph = build(None)
    if not link_tests or not present(m["tests"]):
        return graph, 0.0, None
    from agents.a02_domain_intelligence.test_link import infer_links
    from ecvt.adapters.tests import discover

    waiting = [t for t in discover(present(m["tests"]), tree)[0] if graph.nodes[t.node].attrs.get("unlinked")]
    result = infer_links(waiting, graph, client=client)
    cost = float(result.usage.cost_usd() or 0.0) if result.usage else 0.0
    step = {"waiting": len(waiting), "asked": len(result.asked), "not_sent": len(result.not_sent),
            "linked": len(result.links), "below": len(result.below), "dropped": sum(result.dropped.values()),
            "error": result.error_kinds or None}  # counts and kinds only  # fmt: skip
    return (build(result.links) if result.links else graph), cost, step


def predict(m: dict[str, Any], change: dict[str, Any], arm: str, tmp: Path, dest: Path,
            client: Any = None) -> dict[str, Any]:  # fmt: skip
    """ECVT's answer for one change: the affected test files over its typed records."""
    from ecvt.changes import ingest_change
    from ecvt.code_changes import code_record
    from ecvt.impact import map_impact

    use_model = arm == "model"
    graph, cost, step = base_graph(m, change, tmp / "tree", link_tests=use_model, client=client)
    records = []
    change = {**change, "message": git(m["top"], "log", "-1", "--format=%B", change["commit"]).strip()}
    folder = change_folder(m, change, tmp / "change")
    if folder is not None:
        records.append(ingest_change(folder, root=folder, read_documents=False))
    if m["watched"]["code"]:
        record = code_record(m["top"], change["commit"], paths=m["watched"]["code"], id=f"{change['id']}-code",
                             base=change["base"])  # fmt: skip
        if record.items:
            records.append(record)
    predicted: set[str] = set()
    gap = changed = 0
    counts = {"affected": 0, "unaffected": 0, "unlinked": 0}
    for i, record in enumerate(records):
        impact = map_impact(record, graph, [], change_file=(folder / "change.yaml") if folder and i == 0 else None,
                            use_model=use_model, client=client)  # fmt: skip
        impact.write(dest / f"impact-{i}.json")
        cost += float((impact.usage or {}).get("cost_usd") or 0.0)
        elements = {it.element for it in record.items if it.element and it.change != "unsupported"}
        changed += len(elements)
        if impact.tests is not None:
            predicted |= {t["id"].removeprefix("test:").split("::", 1)[0] for t in impact.tests.affected}
            gap += len(impact.tests.coverage_gap)
            for k in counts:
                counts[k] += impact.tests.counts()[k]
        else:
            gap += len(elements)
    return {"predicted": sorted(predicted), "records": len(records), "changed": changed, "coverage_gap": gap,
            "tests": counts, "test_link": step, "cost_usd": round(cost, 6), "error": None}  # fmt: skip


# ------------------------------------------------------------------ run


def run(m: dict[str, Any], arm: str, runs: int, client: Any = None) -> int:
    from ecvt import egress

    changes = read_changes(m)
    _outside(m["out"], m["top"])
    if m["round"] and not (m["out"] / "truth.lock.json").is_file():
        raise SystemExit(f"round {m['round']!r} re-runs locked changes, and nothing was run yet: run without --round first")
    if arm == "model":
        from ecvt.settings import gate

        if m["policy"] == "false":
            raise SystemExit(f"the model arm sends diffs to a model, and source(s) {', '.join(m['policy_sources'])} "
                             "are send_to_model: false; open them (redacted or true) in ecvt.yaml first")  # fmt: skip
        if not gate("measurement", "the model arm"):
            return 2
        from ecvt.llm import load_env

        load_env()  # the key may live in .env
        if client is None and not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
            raise SystemExit("the model arm needs ANTHROPIC_API_KEY (environment or .env); nothing was run")
    lock(m, changes)  # before the first ECVT call
    total = 0.0
    with egress.session(allow_model=arm == "model", policy=m["policy"], sources=m["policy_sources"],
                        log_path=m["runs_dir"] / "egress.jsonl"):  # fmt: skip
        for k in range(1, runs + 1):
            for change in changes:
                dest = m["runs_dir"] / arm / f"run-{k}" / change["id"]
                if (dest / "prediction.json").is_file():
                    continue  # resumed: kept
                dest.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory() as tmp:
                    try:
                        answer = predict(m, change, arm, Path(tmp), dest, client=client)
                    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
                        answer = {"predicted": [], "records": 0, "changed": 0, "coverage_gap": 0,
                                  "tests": {}, "test_link": None, "cost_usd": 0.0, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}  # fmt: skip
                (dest / "prediction.json").write_text(json.dumps(answer, indent=1) + "\n", encoding="utf-8")
                total += answer["cost_usd"]
                print(f"{arm} run {k} {change['id']}: {len(answer['predicted'])} test file(s)"
                      + (f"; error {answer['error']}" if answer["error"] else ""))  # fmt: skip
    label = f"{arm} (round {m['round']})" if m["round"] else arm
    print(f"{label}: {runs} run(s), ${total:.4f}")
    return 0


# ------------------------------------------------------------------ score


def _spread(values: list[float | None]) -> dict[str, float] | None:
    got = sorted(v for v in values if v is not None)
    if not got:
        return None
    mid = len(got) // 2
    median = got[mid] if len(got) % 2 else (got[mid - 1] + got[mid]) / 2
    return {"min": round(got[0], 3), "median": round(median, 3), "max": round(got[-1], 3)}


def _ratio(x: int, y: int) -> float | None:
    return round(x / y, 3) if y else None


def truths(m: dict[str, Any], held: dict[str, Any]) -> dict[str, tuple[str, set[str]]]:
    """Per change: its method and truth. Labels count only when hashed before the first run."""
    labels = read_labels(m)
    if labels and held["labels_sha256"] is None:
        raise SystemExit("labels.yaml was written after the first run; it cannot be scored (ADR 0054)")
    out = {}
    for cid, t in held["truth"].items():
        if t["a"]:
            out[cid] = ("A", set(t["a"]))
            if cid in labels:
                print(f"note: {cid} has co-changed tests (method A); its label is not used", file=sys.stderr)
        elif t["b_allowed"] and cid in labels:
            out[cid] = ("B", set(labels[cid]))
    return out


def score_arm(m: dict[str, Any], arm: str, truth: dict[str, tuple[str, set[str]]]) -> dict[str, Any] | None:
    runs = sorted((p for p in (m["runs_dir"] / arm).glob("run-*") if p.is_dir()), key=lambda p: int(p.name[4:]))
    if not runs:
        return None
    per: dict[str, list[float | None]] = {k: [] for k in ("p", "r", "pa", "ra", "pb", "rb", "gap", "unl", "cost")}
    errors = link_errors = 0
    kinds: dict[str, int] = {}
    for run_dir in runs:
        c = {m_: [0, 0, 0] for m_ in ("all", "A", "B")}
        gap = changed = unlinked = seen = 0
        cost = 0.0
        for flow in sorted(p for p in run_dir.iterdir() if (p / "prediction.json").is_file()):
            answer = json.loads((flow / "prediction.json").read_text(encoding="utf-8"))
            cost += answer["cost_usd"]
            errors += bool(answer["error"])
            failed = (answer.get("test_link") or {}).get("error")  # a02 failed: the arm ran without it
            if failed:
                link_errors += 1
                for k in failed if isinstance(failed, list) else ["other"]:
                    kinds[k] = kinds.get(k, 0) + 1
            gap, changed = gap + answer["coverage_gap"], changed + answer["changed"]
            t = answer.get("tests") or {}
            unlinked, seen = unlinked + t.get("unlinked", 0), seen + sum(t.values())
            if flow.name not in truth:
                continue
            method, want = truth[flow.name]
            got = set(answer["predicted"])
            for key in ("all", method):
                c[key][0] += len(got & want)
                c[key][1] += len(got - want)
                c[key][2] += len(want - got)
        for key, (tp, fp, fn) in (("", c["all"]), ("a", c["A"]), ("b", c["B"])):
            per["p" + key].append(_ratio(tp, tp + fp))
            per["r" + key].append(_ratio(tp, tp + fn))
        per["gap"].append(_ratio(gap, changed))
        per["unl"].append(_ratio(unlinked, seen))
        per["cost"].append(cost)
    out = {"runs": len(runs), "precision": _spread(per["p"]), "recall": _spread(per["r"]),
           "precision_a": _spread(per["pa"]), "recall_a": _spread(per["ra"]),
           "precision_b": _spread(per["pb"]), "recall_b": _spread(per["rb"]),
           "coverage_gap": _spread(per["gap"]), "unlinked_share": _spread(per["unl"]), "errors": errors,
           "link_errors": link_errors, "link_error_kinds": dict(sorted(kinds.items())),
           "cost_usd": round(sum(v or 0.0 for v in per["cost"]), 4),
           "cost_per_run_usd": _spread(per["cost"])}  # fmt: skip
    assert set(out) == set(ARM_KEYS)
    return out


def score(m: dict[str, Any]) -> dict[str, Any]:
    changes = read_changes(m)
    path = m["out"] / "truth.lock.json"
    if not path.is_file():
        raise SystemExit("no truth lock: nothing was run")
    held = lock(m, changes)  # refuses a changed list or label file
    truth = truths(m, held)
    kinds: dict[str, int] = {}
    for c in changes:
        for side in c["sides"]:
            kinds[side] = kinds.get(side, 0) + 1
    out = {"round": m["round"], "unit": "test file", "contract": "fixed" if m["contract_file"] else "versioned", "n_changes": len(changes),
           "n_method_a": sum(1 for v in truth.values() if v[0] == "A"),
           "n_method_b": sum(1 for v in truth.values() if v[0] == "B"),
           "n_unscored": len(changes) - len(truth), "kinds": dict(sorted(kinds.items())), "rule": RULE,
           "arms": {arm: got for arm in ARMS if (got := score_arm(m, arm, truth)) is not None}}  # fmt: skip
    assert set(out) == set(RATE_KEYS)
    return out


# ------------------------------------------------------------------ main


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                     formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)  # fmt: skip
    parser.add_argument("manifest", type=Path, help="real-repo.yaml, in a working folder outside both repositories")
    what = parser.add_mutually_exclusive_group()
    what.add_argument("--select", action="store_true", help="Apply the change rule: changes.yaml + label-sheet.md ($0).")
    what.add_argument("--score", action="store_true", help="Score the runs against the locked truth ($0).")
    parser.add_argument("--model", action="store_true", help="The model arm (spend.measurement); default: the walk.")
    parser.add_argument("--runs", type=int, default=1, help="Runs of the arm (ADR 0054: walk 1, model 10).")
    parser.add_argument("--rates", type=Path, help="With --score: where the aggregate rates go.")
    parser.add_argument("--round", help="Re-run (and score) the same locked changes in real-repo/rounds/NAME, "
                                        "e.g. after a fix; the first runs are kept.")  # fmt: skip
    args = parser.parse_args(argv)

    m = load(args.manifest)
    if args.round is not None:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,39}", args.round):
            parser.error("--round: letters, digits, '.', '_' or '-', at most 40")
        if args.select:
            parser.error("--round re-runs the locked changes; --select picks them once")
        m["round"], m["runs_dir"] = args.round, m["out"] / "rounds" / args.round
    if args.select:
        return run_select(m)
    if args.score:
        rates = score(m)
        text = json.dumps(rates, indent=1, sort_keys=True) + "\n"
        if args.rates:
            args.rates.parent.mkdir(parents=True, exist_ok=True)
            args.rates.write_text(text, encoding="utf-8")
        print(text, end="")
        return 0
    if args.runs < 1:
        parser.error("--runs must be at least 1")
    return run(m, "model" if args.model else "walk", args.runs)


if __name__ == "__main__":
    sys.exit(main())
