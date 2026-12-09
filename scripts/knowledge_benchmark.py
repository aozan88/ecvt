"""M7-T2: does a09's Knowledge help? Hints on and off over the same model output (ADR 0041).

    python scripts/knowledge_benchmark.py replays --set all --out artifacts/change-m7   # $0
    python scripts/knowledge_benchmark.py derive  --set all --out artifacts/change-m7   # $0
    python scripts/knowledge_benchmark.py report  --set all --out artifacts/change-m7   # $0

Nothing here calls a model. The paid part is the change benchmark's `ecvt` arm, already
run (`change_benchmark.py --arm ecvt`); this script reuses its `impact.json` files.

1. **replays** — for each change of the set, the frozen scenarios replayed on the
   system before and after the change (two local apps), a07's diff written as a change
   flow (`<out>/replays/<change>/`: change.json, regression.json; its walk impact,
   `--no-model`, is not used). Knowledge learns from what the replays observed, never
   from `truth.yaml`.
2. **derive** — per ECVT run (`<out>/ecvt/run-NN/`), a09 learns from each change's
   impact as that run's model mapped it, with what the change's replay observed
   (`<out>/knowledge/run-NN/knowledge.json`): the impact a past flow would have kept.
   Then each change of the run gets `apply_hints`, which leaves the change being mapped
   out of what it learned from (leave-one-change-out). The result is a `knowledge` arm,
   `<out>/knowledge/run-NN/<change>/answer.json`: the ECVT answer with the hinted
   scenarios moved to `rerun`, the same new cases (grade copied) and the same cost (a
   hint is $0). The change benchmark's `--report` lists it as a row.
3. **report** — paired, run by run: selection precision and recall without and with
   hints, how many scenarios were hinted, and **hint precision**: the share of hinted
   scenarios the truth selects (invalidated or rerun; ambiguous ones left out).
   `<out>/knowledge-summary.json`.

A hint needs its signature in `MIN_CHANGES` (2) past changes besides the one mapped, and a
signature starts with the change kind: a set needs three changes of one kind before any
hint is possible (`hintable` in the report). The wallet's eight changes have at most two
of a kind (c1–c2 api, c3–c4 config), so there it measures 0 hints by construction.

The change records the hints are applied with are the replay flows' (`change.json`,
ingested without the model), so learning and hinting see the same item changes.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import yaml

from scripts import change_benchmark as cb

BEFORE_PORT, AFTER_PORT = 8011, 8012
ARM = "knowledge"


# ------------------------------------------------------------------ replays


def _serve(app_dir: Path, port: int, log: Path, config: Path | None = None) -> subprocess.Popen:
    env = {**os.environ, **({"WALLET_CONFIG": str(config)} if config else {})}
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("w", encoding="utf-8") as sink:  # the apps' tracebacks are the change bugs: kept, not shown
        proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app:app", "--app-dir", str(app_dir), "--port", str(port),
             "--log-level", "error"], cwd=cb.REPO_ROOT, env=env, stdout=sink, stderr=subprocess.STDOUT)  # fmt: skip
    for _ in range(100):
        try:
            urllib.request.urlopen(f"http://localhost:{port}/openapi.json", timeout=1)
            return proc
        except OSError:
            time.sleep(0.2)
    proc.terminate()
    raise RuntimeError(f"{app_dir} did not start on port {port}")


def after_app(cid: str) -> tuple[Path, Path | None]:
    """Where the system after the change runs: its own app.py, or the main app with its config."""
    run = yaml.safe_load((cb.CHANGES / cid / "change.yaml").read_text(encoding="utf-8")).get("run") or {}
    if run.get("app"):
        return cb.CHANGES / cid, None
    if run.get("config"):
        return cb.WALLET, cb.CHANGES / cid / run["config"]
    raise ValueError(f"{cid}: change.yaml says neither run.app nor run.config")


def replay(cid: str, flow: Path) -> int:
    """One change flow, both apps fresh (the demo keeps its records in memory)."""
    app_dir, config = after_app(cid)
    before = _serve(cb.WALLET, BEFORE_PORT, flow / "app-before.log")
    try:
        after = _serve(app_dir, AFTER_PORT, flow / "app-after.log", config)
        try:
            from ecvt.cli import main as ecvt

            return ecvt(["impact", "--change", str(cb.CHANGES / cid), "--scenarios", str(cb.FROZEN),
                         "--no-model", "--before-url", f"http://localhost:{BEFORE_PORT}",
                         "--after-url", f"http://localhost:{AFTER_PORT}", "--flow-dir", str(flow)])  # fmt: skip
        finally:
            after.terminate()
            after.wait()
    finally:
        before.terminate()
        before.wait()


def replays(out: Path) -> int:
    failed = []
    for cid in cb.change_ids():
        flow = out / "replays" / cid
        if (flow / "regression.json").is_file():
            print(f"{cid}: replay already there")
            continue
        if replay(cid, flow) != 0:
            failed.append(cid)
    if failed:
        print("replay failed: " + ", ".join(failed), file=sys.stderr)
    return 1 if failed else 0


# ------------------------------------------------------------------ derive


def _expectations() -> dict[str, str]:
    from agents.a09_knowledge.agent import expectation
    from ecvt.schema import read_scenarios_jsonl

    return {s.id: expectation(s.expectation.expected_status) for s in read_scenarios_jsonl(cb.FROZEN)}


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def learn_run(run: Path, out: Path, expectations: dict[str, str]) -> Any:
    """What a09 knows in one run: each change's impact as this run's model mapped it,
    with what its replay observed. `apply_hints` leaves the mapped change out."""
    from agents.a09_knowledge.agent import Knowledge

    knowledge = Knowledge()
    for cid in cb.change_ids():
        flow = out / "replays" / cid
        if (run / cid / "impact.json").is_file() and knowledge.observe(
            _json(flow / "change.json"), _json(run / cid / "impact.json"), _json(flow / "regression.json"),
            expectations,
        ):  # fmt: skip
            knowledge.sources.append((run / cid).as_posix())
    return knowledge


def derive(out: Path) -> int:
    """The knowledge arm from the ECVT arm's runs; returns how many answers it wrote."""
    from agents.a09_knowledge.agent import apply_hints, item_changes
    from ecvt.impact import ImpactRecord

    missing = [cid for cid in cb.change_ids() if not (out / "replays" / cid / "regression.json").is_file()]
    if missing:
        raise SystemExit(f"no replay for {', '.join(missing)}: run `replays` first")
    expectations = _expectations()
    items = {cid: item_changes(_json(out / "replays" / cid / "change.json")) for cid in cb.change_ids()}
    written = 0
    for run in sorted((out / "ecvt").glob("run-*")):
        knowledge = learn_run(run, out, expectations)
        source = knowledge.write(out / ARM / run.name / "knowledge.json").as_posix()
        for cid in cb.change_ids():
            src, dst = run / cid, out / ARM / run.name / cid
            if not (src / "answer.json").is_file():
                continue
            if not (src / "impact.json").is_file():  # the change failed before its impact: no hint
                dst.mkdir(parents=True, exist_ok=True)  # to apply; the arm keeps the failed answer
                for name in ("answer.json", "grade.json"):  # so the report scores every change
                    if (src / name).is_file():
                        shutil.copyfile(src / name, dst / name)
                written += 1
                continue
            impact = ImpactRecord.model_validate_json((src / "impact.json").read_text(encoding="utf-8"))
            apply_hints(impact, items[cid], expectations, knowledge, source=source)
            hinted = sorted(e.id for e in impact.scenarios if e.decided_by == "hint")
            answer = _json(src / "answer.json") | {**cb._labels(impact), "hinted": hinted, "derived_from": "ecvt"}
            dst.mkdir(parents=True, exist_ok=True)
            impact.write(dst / "impact.json")
            cb._write(dst / "answer.json", answer)
            if (src / "grade.json").is_file():
                shutil.copyfile(src / "grade.json", dst / "grade.json")
            written += 1
        print(f"{run.name}: {len(knowledge.signatures)} signatures from {len(knowledge.changes)} changes")
    print(f"{written} answers → {out / ARM}/")
    return written


# ------------------------------------------------------------------ report


def hint_counts(hinted: list[str], labels: dict[str, Any]) -> dict[str, int]:
    """Hinted scenarios the truth selects (right) or leaves untouched (wrong)."""
    skip = {x["id"] for x in labels.get("ambiguous") or []}
    want = {x["id"] for c in cb.CLASSES for x in labels.get(c) or []} - skip
    got = set(hinted) - skip
    return {"right": len(got & want), "wrong": len(got - want), "ambiguous": len(set(hinted) & skip)}


def hintable(learned: dict[str, Any]) -> int:
    """Signatures seen in more than MIN_CHANGES changes: the only ones that can still hint
    once the change being mapped is left out. Zero means no hint is possible at all."""
    from agents.a09_knowledge.agent import MIN_CHANGES

    return sum(len(by_change) > MIN_CHANGES for by_change in learned["signatures"].values())


def pair(run: str, out: Path) -> dict[str, Any]:
    """One run, both sides: the ECVT answer and the same answer with hints."""
    pooled = {side: {"tp": 0, "fp": 0, "fn": 0} for side in ("off", "on")}
    hints = {"right": 0, "wrong": 0, "ambiguous": 0}
    changes_hinted = []
    for cid in cb.change_ids():
        labels = cb.truth(cid)
        on = json.loads((out / ARM / run / cid / "answer.json").read_text(encoding="utf-8"))
        off = json.loads((out / "ecvt" / run / cid / "answer.json").read_text(encoding="utf-8"))
        for side, answer in (("off", off), ("on", on)):
            for k, v in cb.selection_counts(answer, labels)["selected"].items():
                pooled[side][k] += v
        for k, v in hint_counts(on.get("hinted") or [], labels).items():
            hints[k] += v
        changes_hinted += [cid] if on.get("hinted") else []
    learned = _json(out / ARM / run / "knowledge.json")
    row: dict[str, Any] = {"run": run, "hints": hints, "signatures": len(learned["signatures"]),
                           "hintable": hintable(learned), "changes_hinted": changes_hinted,
                           "hint_precision": cb._ratio(hints["right"], hints["right"] + hints["wrong"])}  # fmt: skip
    for side, k in pooled.items():
        row[side] = {"precision": cb._ratio(k["tp"], k["tp"] + k["fp"]),
                     "recall": cb._ratio(k["tp"], k["tp"] + k["fn"]), **k}  # fmt: skip
    return row


def report(out: Path) -> dict[str, Any]:
    runs = sorted(p.name for p in (out / ARM).glob("run-*")
                  if all((p / cid / "answer.json").is_file() for cid in cb.change_ids()))  # fmt: skip
    if not runs:
        raise SystemExit(f"no complete run under {out / ARM}: run `derive` first")
    rows = [pair(r, out) for r in runs]
    metrics = {f"{side}_{m}": cb._spread([r[side][m] for r in rows]) for side in ("off", "on")
               for m in ("precision", "recall")}  # fmt: skip
    metrics["hint_precision"] = cb._spread([r["hint_precision"] for r in rows])
    metrics["hints"] = cb._spread([float(sum(r["hints"].values())) for r in rows])
    metrics["hintable"] = cb._spread([float(r["hintable"]) for r in rows])
    summary = {"runs": len(rows), "changes": len(cb.change_ids()), "set": cb.SET,
               "signatures": cb._spread([float(r["signatures"]) for r in rows]),
               "recall_gain_runs": sum(r["on"]["recall"] > r["off"]["recall"] for r in rows
                                       if r["on"]["recall"] is not None and r["off"]["recall"] is not None),
               "cost_usd": 0.0, "metrics": metrics, "per_run": rows}  # fmt: skip
    cb._write(out / "knowledge-summary.json", summary)
    print(table(summary))
    return summary


def table(summary: dict[str, Any]) -> str:
    def cell(key: str) -> str:
        m = summary["metrics"].get(key)
        return "–" if m is None else f"{m['median']} ({m['min']}–{m['max']})"

    return "\n".join([
        "| hints | n | selection P | selection R | hinted / run | hint precision |",
        "|---|---|---|---|---|---|",
        f"| off | {summary['runs']} | {cell('off_precision')} | {cell('off_recall')} | – | – |",
        (f"| on | {summary['runs']} | {cell('on_precision')} | {cell('on_recall')} | {cell('hints')} "
         f"| {cell('hint_precision')} |"),
        "",
        (f"Recall higher with hints in {summary['recall_gain_runs']} of {summary['runs']} runs; "
         f"signatures learned per run: {(summary['signatures'] or {}).get('median')}, "
         f"of which could hint: {cell('hintable')}; $0."),
    ])  # fmt: skip


# ------------------------------------------------------------------ main


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("step", choices=("replays", "derive", "report", "all"))
    parser.add_argument("--set", default="v1", help="v1 | v2 | all (changes/benchmark.yaml)")
    parser.add_argument("--out", type=Path, help="Default: artifacts/change-<set>/ (artifacts/change/ for v1).")
    args = parser.parse_args(argv)
    cb.SET = args.set
    out = (args.out or (cb.REPO_ROOT / "artifacts" / ("change" if args.set == "v1" else f"change-{args.set}")))
    out = out.resolve()
    if args.step in ("replays", "all") and replays(out) != 0:
        return 1
    if args.step in ("derive", "all"):
        derive(out)
    if args.step in ("report", "all"):
        report(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
