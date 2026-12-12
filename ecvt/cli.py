"""`ecvt run` — the M1 chain in one command (M1-T7).

    ecvt run --target examples/wallet-api

Generate → Execute → Evaluate, writing `scenarios.jsonl`, `executions.jsonl`
and `scores.jsonl` plus a `run.json` holding tokens, cost and timing.

The chain is deliberately a fixed sequence here, not an orchestrator: the
Manager that routes by intent arrives in M2 (ADR 0008). Each stage calls the
agent's own entry point, so when the Manager takes over it wraps these same
functions rather than replacing them (ADR 0009).

A stage that fails stops the chain and says which one, but anything already
written stays on disk — a run that died in Evaluation still leaves its
executions to look at.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agents.a06_evaluation.agent import DEFAULT_JUDGE_PARALLEL
from ecvt import audit, tracing
from ecvt.execution import DEFAULT_BASE_URL
from ecvt.llm import DEFAULT_MANAGER_MODEL, DEFAULT_SUBAGENT_MODEL, Usage, load_env
from ecvt.reporting import (
    REPO_ROOT,
    TREND_DOC,
    build_report,
    current_commit,
    record_latest,
    record_trend,
)
from ecvt.results import write_executions_jsonl
from ecvt.schema import read_scenarios_jsonl, write_scenarios_jsonl
from ecvt.scoring import judge_policy, summarize, write_scores_jsonl
from plugins._base.plugin import PluginContext
from plugins._base.plugin import load as load_plugin

SPEC_NAME = "openapi.json"


class StageError(RuntimeError):
    """A stage could not produce its output; the chain stops here."""


def _spec_path(target: str) -> Path:
    path = Path(target)
    if path.is_file():
        return path
    spec = path / SPEC_NAME
    if not spec.exists():
        raise StageError(
            f"no {SPEC_NAME} in {target}. Start the target and snapshot its spec, "
            f"e.g. curl -s {DEFAULT_BASE_URL}/openapi.json -o {spec}"
        )
    return spec


def _stage(label: str, index: int, total: int) -> None:
    print(f"[{index}/{total}] {label}", flush=True)


class Progress:
    """Which step a run is on, as a small JSON file (`--status-file`, ADR 0016).

    `ecvt serve` points this at the run's directory and the browser UI polls it.
    The printed `[n/3]` lines stay for people; this file is the contract for
    programs, so a reworded line cannot break the progress display. Each write
    replaces the whole file, so a reader never sees half of one. Without a path
    every call is a no-op.
    """

    def __init__(self, path: str | Path | None, steps: list[str]) -> None:
        self.path = Path(path) if path else None
        self.steps = steps

    def at(self, step: str, detail: str = "") -> None:
        self._write({"current": step, "detail": detail})

    def finish(self) -> None:
        self._write({"current": None, "detail": "done"})

    def _write(self, fields: dict[str, Any]) -> None:
        if self.path is None:
            return
        payload = {"steps": self.steps, **fields, "updated_at": datetime.now(UTC).isoformat()}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(payload) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)


def _run_safety(args: argparse.Namespace, out_dir: Path, audit_path: Path | None = None) -> Any:
    """M8-T4: environment, host allowlist, rate limit and kill switch of this run."""
    from ecvt import run_safety

    safety = run_safety.build(
        base_url=args.base_url, target_dir=args.target, environment=args.environment,
        rate_per_s=args.rate_limit, kill_file=args.kill_file, allow_prod_writes=args.allow_prod_writes,
        out_dir=out_dir, audit_path=audit_path,
    )  # fmt: skip
    print(f"run safety — {safety.describe()}", flush=True)
    return run_safety.activate(safety)


def _test_data(args: argparse.Namespace) -> Any:
    """M8-T5: the target's test_data contract (or none) for this run."""
    from ecvt import test_data
    from ecvt.run_safety import target_settings

    lifecycle = test_data.TestDataRun(contract=target_settings(args.target).get("test_data"))
    if lifecycle.contract is not None:
        print(f"test data — names start with {lifecycle.stamp_prefix}; "
              f"{len(lifecycle.contract.resources)} resource rule(s) for cleanup", flush=True)
    return test_data.activate(lifecycle)


def _cleanup_report(lifecycle: Any, out_dir: Path) -> bool:
    """Write cleanup.json; False when the contract requires a clean run and data was left."""
    from ecvt.test_data import summary, write_report

    if lifecycle is None or lifecycle.report is None:
        return True
    write_report(out_dir, lifecycle.report)
    print("      " + summary(lifecycle.report))
    return lifecycle.report["ok"] or not lifecycle.report.get("required")


def _open_audit(args: argparse.Namespace, run_dir: Path, run_id: str, via: str) -> audit.RunAudit:
    """M8-T7 (ADR 0046): the run's audit.jsonl, opened before anything is sent; old audit
    files past `audit.retention_days` are removed, and the removal is an event here."""
    ra = audit.RunAudit.open(run_dir, run_id, via=via, target=args.target, plugin=args.plugin,
                             environment=args.environment, status_file=args.status_file)  # fmt: skip
    if days := audit.retention_days(args.target):
        audit.prune(Path(args.out_dir), days, ra.log)
    return ra


def _left_behind(out_dir: Path) -> int:
    print(f"\nStopped: test data left on the target (test_data.required); see {out_dir}/cleanup.json",
          file=sys.stderr)  # fmt: skip
    return 1


def run_chain(args: argparse.Namespace) -> int:
    with tracing.span("ecvt run", {"ecvt.via": "chain", "ecvt.target": args.target,
                                   "ecvt.plugin": args.plugin}) as root:  # fmt: skip
        return _run_chain(args, root)


def _run_chain(args: argparse.Namespace, root: Any) -> int:
    out_dir = Path(args.out_dir)
    if args.timestamped:
        out_dir = out_dir / "runs" / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_id = audit.new_run_id()
    ra = _open_audit(args, out_dir, run_id, "chain")
    code, status = 1, "failed"
    try:
        code = _chain(args, root, out_dir, run_id, ra)
        status = "completed"
        return code
    finally:
        ra.close(status, code)


def _chain(args: argparse.Namespace, root: Any, out_dir: Path, run_id: str, ra: audit.RunAudit) -> int:
    # Resolved before anything is spent: an unknown or unimplemented plugin
    # must fail here, not after a paid scenario-generation call.
    safety = _run_safety(args, out_dir)
    lifecycle = _test_data(args)
    plugin = load_plugin(args.plugin, PluginContext(base_url=args.base_url, timeout_s=args.timeout,
                                                    safety=safety, test_data=lifecycle))  # fmt: skip
    out_dir.mkdir(parents=True, exist_ok=True)
    root.set_attrs({"ecvt.run_dir": str(out_dir)})

    scenarios_path = out_dir / "scenarios.jsonl"
    executions_path = out_dir / "executions.jsonl"
    scores_path = out_dir / "scores.jsonl"
    total = 3
    started = time.perf_counter()
    usage = Usage(model=args.model)
    # Per stage as well as in total, so a run says what generation and judging
    # each cost (M4-T4: the judge's share was a guess). Execution calls no model.
    by_stage: dict[str, dict[str, Any]] = {}
    steps = ["generate", "execute", "evaluate"] + (["report"] if args.report or args.record else [])
    progress = Progress(args.status_file, steps)

    # --- 1. generate (or reuse)
    with tracing.span("generate"):
        if args.scenarios:
            _stage(f"reusing scenarios from {args.scenarios}", 1, total)
            progress.at("generate", "reusing scenarios")
            ra.source("scenarios", args.scenarios)
            scenarios = read_scenarios_jsonl(args.scenarios)
            # A run directory stands on its own: the reports read the scenarios from
            # it, so a reused set is copied in rather than referenced.
            if Path(args.scenarios).resolve() != scenarios_path.resolve():
                shutil.copyfile(args.scenarios, scenarios_path)
            spec_title = None
        else:
            from agents.a03_scenario_generator.agent import generate_scenario_set
            from ecvt.llm import StructuredCallError

            _stage("generating scenarios", 1, total)
            progress.at("generate", "generating scenarios")
            spec = _spec_path(args.target)
            ra.source("spec", spec)
            try:
                scenario_set, result = generate_scenario_set(
                    spec_path=spec,
                    target=args.target,
                    model=args.scenario_model or args.model,
                    per_category=args.per_category,
                )
            except StructuredCallError as exc:
                raise StageError(exc.explain("scenario generation failed")) from exc
            _merge(usage, result.usage)
            by_stage["generate"] = {**_stage_cost(result.usage), "model": result.usage.model,
                                    "attempts": result.attempts}
            write_scenarios_jsonl(scenarios_path, scenario_set)
            scenarios = scenario_set.scenarios
            spec_title = scenario_set.spec_title
            counts = ", ".join(f"{k}={v}" for k, v in scenario_set.category_counts().items())
            print(f"      {len(scenarios)} scenarios · {counts}")

    if not scenarios:
        raise StageError("no scenarios to run")

    # --- 2. execute
    with tracing.span("execute"):
        _stage(f"running against {args.base_url} via {plugin.name}", 2, total)
        progress.at("execute", f"{len(scenarios)} scenarios via {plugin.name}")
        records = asyncio.run(plugin.execute(scenarios))
        write_executions_jsonl(executions_path, records)
        outcomes: dict[str, int] = {}
        for record in records:
            outcomes[record.outcome.value] = outcomes.get(record.outcome.value, 0) + 1
        print("      " + ", ".join(f"{k}={v}" for k, v in sorted(outcomes.items())))
        clean = _cleanup_report(lifecycle, out_dir)

    # --- 3. evaluate
    with tracing.span("evaluate"):
        from agents.a06_evaluation.agent import EvalServerError, score_scenarios

        scoring = "rules only" if args.no_judge else "rules + judge"
        _stage(f"scoring ({scoring})", 3, total)
        progress.at("evaluate", scoring)
        try:
            scores, judge_usage = score_scenarios(
                scenarios,
                records,
                model=args.model,
                use_judge=not args.no_judge,
                max_parallel=args.max_parallel,
                plugin=plugin.name,
            )
        except EvalServerError as exc:
            raise StageError(str(exc)) from exc
        if not scores:
            raise StageError("no scenario had a matching execution record")
        _merge(usage, judge_usage)
        by_stage["evaluate"] = _stage_cost(judge_usage)
        write_scores_jsonl(scores_path, scores)
        ra.decisions(scores_path)

    stats = summarize(scores)
    elapsed = time.perf_counter() - started
    run_meta: dict[str, Any] = {
        "run_id": run_id,
        "target": args.target,
        "base_url": args.base_url,
        "plugin": plugin.name,
        "spec_title": spec_title,
        "finished_at": datetime.now(UTC).isoformat(),
        # Millisecond precision on purpose: run.json is machine-read for the
        # trend table, and a fast run rounded to 0.0s loses the measurement.
        # The printed line below rounds for humans instead.
        "elapsed_s": round(elapsed, 3),
        "model": args.model,
        "scenario_model": args.scenario_model or args.model,
        "judge_enabled": not args.no_judge,
        "judge_policy": judge_policy(),
        "scenarios": len(scenarios),
        **stats,
        # The total is the sum of the stages, each priced at its own model:
        # `usage` merges tokens under one model, which misprices a run whose
        # generator differs from its judge (M4-T5).
        "usage": {**usage.as_dict(), "cost_usd": _total_cost(by_stage), "by_stage": by_stage},
        # M8-T7: every model call of the run per model, failed attempts included;
        # the M8-T10 budget cap reads model_usage.cost_usd.
        "model_usage": audit.model_usage(),
        **_budget_meta(),
    }
    (out_dir / "run.json").write_text(
        json.dumps(run_meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    root.set_attrs(_trace_summary(run_meta))

    print()
    print("      " + ", ".join(f"{k}={v}" for k, v in sorted(stats["verdicts"].items())))
    print(f"      defects suspected: {stats['defects_suspected']} · judged: {stats['judged']}")
    print(f"      tokens: {usage.total_tokens} · cost: {_total_cost(by_stage)}")
    print(f"      {elapsed:.1f}s → {out_dir}/")

    if args.report or args.record:
        progress.at("report", "Dev + Business reports")
        _write_report(args, out_dir)
    progress.finish()
    return 0 if clean else _left_behind(out_dir)


def manager_request(target: str, plugin: str) -> str:
    """What `ecvt run --manager` asks the Manager. Slots are spelled out so the
    intent and slot extraction is not what a CLI run is testing."""
    return (
        f"Run a full validation of target_system={target} with plugin={plugin}: "
        "build the domain model, generate scenarios, execute them and score the results."
    )


def _a03_gets_domain_model() -> bool:
    from agents.a01_manager.runners import a03_gets_domain_model

    return a03_gets_domain_model()


def export_run_files(state: dict[str, Any], runs_dir: Path, elapsed_s: float = 0.0) -> Path:
    """Turn the Manager's per-stage JSON artifacts into the M1 file set
    (scenarios / executions / scores .jsonl + run.json) so reporting is unchanged."""
    from ecvt.results import ExecutionRecord
    from ecvt.schema import ScenarioSet
    from ecvt.scoring import ScenarioScore

    run_dir = runs_dir / state["run_id"]

    def artifact(stage: str) -> dict[str, Any] | None:
        ref = state["stages"][stage]["artifact_ref"]
        return json.loads((runs_dir / ref).read_text(encoding="utf-8")) if ref else None

    if (sg := artifact("scenario_gen")) is not None:
        write_scenarios_jsonl(
            run_dir / "scenarios.jsonl", ScenarioSet.model_validate(sg["scenario_set"])
        )
    if (ex := artifact("execution")) is not None:
        write_executions_jsonl(
            run_dir / "executions.jsonl",
            [ExecutionRecord.model_validate(r) for r in ex["records"]],
        )
    if (ev := artifact("evaluation")) is not None:
        write_scores_jsonl(
            run_dir / "scores.jsonl", [ScenarioScore.model_validate(x) for x in ev["scores"]]
        )

    stage_usage = [state["stages"][s].get("usage") or {} for s in state["plan"]]
    session = state.get("manager_session") or {}
    subagent_cost = sum(float(u.get("cost_usd") or 0) for u in stage_usage)
    manager_cost = float(session.get("total_cost_usd") or 0)
    meta = {
        "target": state["intent"]["slots"].get("target_system") if state["intent"] else None,
        "base_url": os.environ.get("ECVT_BASE_URL", DEFAULT_BASE_URL),
        "plugin": (state["intent"]["slots"].get("plugin") if state["intent"] else None)
        or "rest_api",
        "via": "manager",
        "manager_mode": session.get("mode", "agent"),
        "run_id": state["run_id"],
        "elapsed_s": round(elapsed_s, 3),
        "status": state["status"],
        "stages": {s: state["stages"][s]["status"] for s in state["plan"]},
        "judged": (state["stages"]["evaluation"].get("metrics") or {}).get("judged"),
        # Always on: --no-judge is refused with --manager (MANAGER_UNSUPPORTED),
        # so there is no run through here with the judge off.
        "judge_enabled": True,
        "model": os.environ.get("ECVT_SUBAGENT_MODEL"),
        # Which arm of ADR 0012 this run belongs to; without it two runs that
        # differ only in what a03 was handed cannot be told apart afterwards.
        "a03_domain_model": "on" if _a03_gets_domain_model() else "off",
        "usage": {
            "total_tokens": sum(int(u.get("total_tokens") or 0) for u in stage_usage),
            "cost_usd": round(subagent_cost + manager_cost, 6),
            "subagent_cost_usd": round(subagent_cost, 6),
            "manager_cost_usd": round(manager_cost, 6),
            "manager_turns": session.get("num_turns"),
            # Tokens and cost per model inside the Manager's own session, as the
            # SDK reports them. manager_cost_usd above is their total and stays;
            # this says which model spent it. The Manager runs on Sonnet, so a
            # Haiku row here is what relaying stage results cost, not the work
            # itself — the stage runners' own spend is subagent_cost_usd.
            "manager_model_usage": session.get("model_usage") or {},
            # Each stage runner's own spend; with the Manager's row above, the
            # whole run's cost by where it went (M4-T4).
            "by_stage": {
                s: {k: u.get(k) for k in ("calls", "total_tokens", "cost_usd") if k in u}
                for s, u in zip(state["plan"], stage_usage, strict=True)
            },
        },
        # M8-T7: per model, the Manager's SDK session (Sonnet, Haiku relays) apart from
        # every stage model call — an abandoned stage thread's calls included.
        "model_usage": audit.model_usage(session),
        **_budget_meta(),
    }
    (run_dir / "run.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return run_dir


# Flags run_chain honours that run_via_manager cannot: a stage runner is called
# with a `stage_input` dict (run_id, stage, slots, upstream — see
# agents/a01_manager/runners.py) that has nowhere to carry them. Ignoring one
# silently turned a measurement into a wrong measurement: `n_run.py --manager
# --scenarios <set>` reported the scenario set as frozen while the Manager
# generated a fresh one every run. They are refused instead.
MANAGER_UNSUPPORTED = (
    "scenarios", "no_judge", "per_category", "timeout", "max_parallel", "scenario_model",
)  # fmt: skip


def unsupported_with_manager(
    parser: argparse.ArgumentParser, args: argparse.Namespace
) -> list[str]:
    """The --manager-incompatible flags this invocation actually set.

    Compared against a bare `run`, not `parser.get_default()`: these options are
    declared on the `run` subparser, so the top-level parser reports None for
    every one of them and each would read as changed.
    """
    bare = parser.parse_args(["run"])
    return [
        "--" + dest.replace("_", "-")
        for dest in MANAGER_UNSUPPORTED
        if getattr(args, dest, None) != getattr(bare, dest, None)
    ]


def run_via_manager(args: argparse.Namespace) -> int:
    """M2-T4: the same run, routed through the Manager (intent -> plan -> 4 stages)."""
    attrs = {"ecvt.via": "manager", "ecvt.manager_mode": args.manager_mode,
             "ecvt.target": args.target, "ecvt.plugin": args.plugin}  # fmt: skip
    with tracing.span("ecvt run --manager", attrs) as root:
        return _run_via_manager(args, root)


def _run_via_manager(args: argparse.Namespace, root: Any) -> int:
    from agents.a01_manager.agent import new_run_id

    runs_dir = Path(args.out_dir) / "runs"
    run_id = new_run_id()
    ra = _open_audit(args, runs_dir / run_id, run_id, f"manager:{args.manager_mode}")
    code, status = 1, "failed"
    try:
        code = _manager(args, root, runs_dir, run_id, ra)
        status = "completed"
        return code
    finally:
        state_file = runs_dir / run_id / "state.json"
        state = json.loads(state_file.read_text(encoding="utf-8")) if state_file.is_file() else {}
        ra.close(state.get("status") or status, code, session=state.get("manager_session"),
                 skip=("state.tmp",))  # fmt: skip


def _budget_meta() -> dict[str, Any]:
    """`run.json` `budget` when a cap is set (M8-T10)."""
    from ecvt import budget

    b = budget.current()
    return {"budget": b.summary()} if b is not None and b.capped else {}


def _manager_cap(max_budget: float) -> float:
    """The a01 SDK session's own cap: --max-budget, lowered to the room the project's
    budget has left (M8-T10)."""
    from ecvt import budget

    b = budget.current()
    room = b.remaining() if b is not None else None
    return max_budget if room is None else min(max_budget, room)


def _manager(args: argparse.Namespace, root: Any, runs_dir: Path, run_id: str, ra: audit.RunAudit) -> int:
    from agents.a01_manager.agent import STAGES as MANAGER_STAGES
    from agents.a01_manager.agent import run_manager
    from agents.a01_manager.planner import run_planned

    # Same fail-fast as run_chain: the Manager would otherwise spend a02 and a03
    # before its execution stage found the plugin unusable.
    safety = _run_safety(args, Path(args.out_dir), audit_path=ra.log.path)
    lifecycle = _test_data(args)
    load_plugin(args.plugin, PluginContext(base_url=args.base_url, safety=safety, test_data=lifecycle))
    ra.source("spec", Path(args.target) if Path(args.target).is_file() else Path(args.target) / SPEC_NAME)
    os.environ["ECVT_BASE_URL"] = args.base_url
    os.environ["ECVT_SUBAGENT_MODEL"] = args.model
    started = time.perf_counter()
    print(f"[manager:{args.manager_mode}] {run_id}", flush=True)
    stages = list(MANAGER_STAGES)
    report = args.report or args.record
    progress = Progress(args.status_file, ["intent", *stages] + (["report"] if report else []))
    progress.at("intent", "Manager reads the request")

    async def drive() -> None:
        async for msg in run_manager(
            manager_request(args.target, args.plugin),
            run_id=run_id,
            runs_dir=runs_dir,
            max_budget_usd=_manager_cap(args.max_budget),
        ):
            for block in getattr(msg, "content", None) or []:
                if type(block).__name__ == "ToolUseBlock":
                    tool = block.name.split("__")[-1]
                    print(f"      -> {tool}", flush=True)
                    if (stage := tool.removeprefix("run_")) in stages:
                        progress.at(stage, tool)

    def on_event(kind: str, payload: dict[str, Any]) -> None:
        """Planner mode: the same progress the agent loop's tool calls gave."""
        if kind == "plan":
            plan = " → ".join(p["stage"] for p in payload["plan"]) or "-"
            print(f"      -> plan_run: {payload['intent']} · {payload['next_action']} · {plan}")
        elif kind == "stage_start":
            print(f"      -> run_{payload['stage']} (attempt {payload['attempt']})", flush=True)
            progress.at(payload["stage"], f"run_{payload['stage']}")

    if args.manager_mode == "agent":
        asyncio.run(drive())
    else:
        run_planned(
            manager_request(args.target, args.plugin),
            run_id=run_id,
            runs_dir=runs_dir,
            model=args.manager_model,
            on_event=on_event,
        )
    state = json.loads((runs_dir / run_id / "state.json").read_text(encoding="utf-8"))
    for s in state["plan"]:
        rec = state["stages"][s]
        print(f"      {s}: {rec['status']} (attempts {rec['attempts']}) {rec['summary'] or ''}")
    out_dir = export_run_files(state, runs_dir, time.perf_counter() - started)
    clean = _cleanup_report(lifecycle, out_dir)  # M8-T5, also for a failed run
    ra.decisions(out_dir / "scores.jsonl")
    if tracing.enabled():
        meta = json.loads((out_dir / "run.json").read_text(encoding="utf-8"))
        root.set_attrs({"ecvt.run_dir": str(out_dir), "ecvt.run_id": run_id,
                        **_trace_summary(meta)})  # fmt: skip
    print(f"      {state['status']} in {time.perf_counter() - started:.1f}s → {out_dir}/")
    if (state["result"] or {}).get("summary"):
        print(f"      {state['result']['summary']}")
    if state["status"] != "completed":
        return 1
    if args.report or args.record:
        progress.at("report", "Dev + Business reports")
        _write_report(args, out_dir)
    progress.finish()
    return 0 if clean else _left_behind(out_dir)


def _write_report(args: argparse.Namespace, out_dir: Path) -> None:
    """Catch rate against the target's baseline, if it has one.

    Part of `run` rather than a separate command: as its own step it was one
    more thing to remember, and a run without its number is half a result.
    A target with no baseline is normal — not every system ships one — so the
    absence is reported, not treated as a failure.
    """
    from ecvt.audience_reports import write_reports

    written = write_reports(out_dir)
    print(f"      Dev + Business reports → {', '.join(p.name for p in written)}")

    baseline = Path(args.target) / "ground_truth.yaml"
    if not baseline.exists():
        print(f"      no baseline at {baseline}, so no catch rate")
        return

    report, stats = build_report(out_dir, baseline)
    (out_dir / "report.md").write_text(report + "\n", encoding="utf-8")
    print(f"      catch rate: {stats['catch_rate']} known defects → {out_dir}/report.md")
    if stats["unattributed_failures"]:
        print(
            f"      {stats['unattributed_failures']} failure(s) fit no known defect"
            " — read them: outside the baseline, or false positives"
        )
    if args.record:
        commit = current_commit()
        trend = record_trend(stats, commit)
        latest = record_latest(report, commit)
        print(f"      recorded in {_display(trend)} and {_display(latest)}")


def _display(path: Path) -> str:
    """Repo-relative when it can be, absolute otherwise.

    Formatting a path must not be able to fail a run that already did its
    work: `relative_to` raises for anything outside the repo.
    """
    try:
        return str(path.relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def _trace_summary(meta: dict[str, Any]) -> dict[str, Any]:
    """The run's headline figures on its root span, so a trace list sorts by them."""
    usage = meta.get("usage") or {}
    out: dict[str, Any] = {
        "ecvt.scenarios": meta.get("scenarios"),
        "ecvt.judged": meta.get("judged"),
        "ecvt.cost_usd": usage.get("cost_usd"),
        "ecvt.total_tokens": usage.get("total_tokens"),
        "ecvt.status": meta.get("status"),
    }
    for verdict, n in (meta.get("verdicts") or {}).items():
        out[f"ecvt.verdicts.{verdict}"] = n
    return out


def _total_cost(by_stage: dict[str, dict[str, Any]]) -> float | None:
    costs = [s.get("cost_usd") for s in by_stage.values()]
    if any(c is None for c in costs):
        return None  # a model with no price: say so rather than under-count
    return round(sum(costs), 6)


def _stage_cost(part: Usage) -> dict[str, Any]:
    return {"calls": part.calls, "total_tokens": part.total_tokens, "cost_usd": part.cost_usd()}


def _merge(total: Usage, part: Usage) -> None:
    for name in ("standard", "long_prompt"):
        into, src = getattr(total, name), getattr(part, name)
        into.input_tokens += src.input_tokens
        into.output_tokens += src.output_tokens
        into.cache_read_tokens += src.cache_read_tokens
        into.cache_write_tokens += src.cache_write_tokens
        into.calls += src.calls


def write_graph(args: argparse.Namespace) -> int:
    """`ecvt graph`: build the canonical domain graph by code — no model call."""
    from ecvt.adapters import build_graph
    from ecvt.graph import GraphError
    from ecvt.settings import ownership_map

    try:
        owners = args.ownership or ownership_map()
        if args.sources:
            inputs = _graph_inputs_from_sources(args)
        else:
            spec = _spec_path(args.target)
            target_dir = spec.parent
            config = args.config or (target_dir / "config.yaml" if (target_dir / "config.yaml").exists() else None)
            inputs = {"target": target_dir.name, "spec": spec, "config": config, "schema": args.schema,
                      "docs": args.docs, "integration_docs": args.integration_docs,
                      "flags": getattr(args, "flags", None), "schedules": getattr(args, "schedules", None)}  # fmt: skip
        target = inputs.pop("target")
        tests = inputs.pop("tests", None) or args.tests
        graph = _with_test_links(args, tests, lambda links: build_graph(
            target, **inputs, scenarios=args.scenarios, ownership=owners, root=Path.cwd(),
            tests=tests, test_links=links))  # fmt: skip
        out = graph.write(args.out)
    except (StageError, GraphError, OSError, ValueError) as exc:
        print(f"Could not build the graph: {exc}", file=sys.stderr)
        return 1
    counts = ", ".join(f"{k}={v}" for k, v in graph.counts().items())
    print(f"{out}: {counts}; edges={len(graph.edges)}")
    return 0


def _with_test_links(args: argparse.Namespace, tests: list[str] | None, build: Any) -> Any:
    """The graph, with the project's tests (M8-T8). With --link-tests-with-model the tests
    code could not link go to one strict a02 call, and its quoted links are added."""
    graph = build(None)
    if tests:
        found = [n for n in graph.nodes.values() if n.type == "test"]
        unlinked = [n for n in found if n.attrs.get("unlinked")]
        print(f"tests: {len(found)} found, {len(found) - len(unlinked)} linked by code, {len(unlinked)} unlinked",
              file=sys.stderr)  # fmt: skip
    if not tests or not getattr(args, "link_tests_with_model", False):
        return graph
    from agents.a02_domain_intelligence.test_link import infer_links
    from ecvt.adapters.tests import discover

    waiting = [t for t in discover(tests, Path.cwd())[0] if graph.nodes[t.node].attrs.get("unlinked")]
    result = infer_links(waiting, graph, model=args.model)
    cost = result.usage.cost_usd() if result.usage else None
    print(f"tests: a02 linked {len(result.links)} of {len(result.asked)} asked"
          + (f", {len(result.not_sent)} over the cap" if result.not_sent else "")
          + (f", {len(result.below)} below the confidence floor" if result.below else "")
          + (f"; ${cost}" if cost is not None else ""), file=sys.stderr)  # fmt: skip
    if result.error:
        print(f"tests: {result.error}", file=sys.stderr)
    return build(result.links) if result.links else graph


def _graph_inputs_from_sources(args: argparse.Namespace) -> dict[str, Any]:
    """`ecvt graph --sources ecvt.yaml`: the graph's inputs are read from the access layer
    (ADR 0045), not from flags. One repo source with a contract; db sources' schema files;
    docs sources by kind. URL sources are not fetched here (they are listed and skipped)."""
    from ecvt import sources

    if (args.target != "examples/wallet-api" or args.config or args.schema or args.docs or args.integration_docs
            or getattr(args, "flags", None) or getattr(args, "schedules", None)):  # fmt: skip
        raise ValueError("--sources replaces --target, --config, --schema, --docs, --integration-docs, --flags "
                         "and --schedules")
    project = sources.load(args.sources)
    repos = [s for s in project.of_type("repo") if s.contract]
    if len(repos) != 1:
        raise ValueError(f"{project.file}: the graph needs exactly one repo source with a `contract`; found {len(repos)}")
    repo = repos[0]
    if repo.path is None:
        raise ValueError(f"source {repo.id!r} is a URL; check it out and point `path` at it")
    configs = [project.path(repo, c) for c in repo.config]
    if len(configs) > 1:
        raise ValueError(f"source {repo.id!r}: the graph reads one config file; found {len(configs)}")
    schema = [str(p) for s in project.of_type("db") for p in project.schema_files(s)]
    docs: dict[str, list[str]] = {"decision": [], "integration": []}
    for source in project.of_type("docs"):
        if source.path is None:
            print(f"skipped source {source.id!r}: URL documents are not fetched yet", file=sys.stderr)
            continue
        docs[source.kind] += [str(p) for p in project.doc_files(source)]
    tests = [str(project.path(repo, t)) for t in repo.tests]
    objects = sorted({o for s in project.of_type("db") for o in s.objects})
    return {"target": project.name, "spec": project.path(repo, repo.contract),
            "config": configs[0] if configs else None, "schema": schema or None,
            "docs": docs["decision"] or None, "integration_docs": docs["integration"] or None,
            "tests": tests or None, "flags": [str(project.path(repo, f)) for f in repo.flags] or None,
            "schedules": [str(project.path(repo, f)) for f in repo.schedules] or None,
            "db_objects": objects if schema else None}  # fmt: skip


def list_sources(args: argparse.Namespace) -> int:
    """`ecvt sources`: what the access layer may read, with env var names and whether each
    is set. Never a value (ADR 0045)."""
    from ecvt import sources

    try:
        project = sources.load(args.path)
    except sources.SourcesError as exc:
        print(f"Cannot use the config: {exc}", file=sys.stderr)
        return 1
    rows = project.describe()
    if args.json:
        print(json.dumps({"project": project.name, "sources": rows}, indent=2))
        return 0
    print(f"{project.file} · project {project.name} · {len(rows)} source(s)")
    for row in rows:
        extra = [f"env {row['environment']}", f"auth {row['auth']}"] if row["type"] == "target" else []
        extra += [f"rows {'on' if row['rows'] else 'off'}"] if row["type"] == "db" else []
        print(f"  {row['id']:<16} {row['type']:<12} {row['location']} · send_to_model {row['send_to_model']}"
              + "".join(f" · {e}" for e in extra) + (f" · owner {row['owner']}" if row["owner"] else ""))  # fmt: skip
        for field, cred in row["credentials"].items():
            print(f"      {field}: ${cred['env']} ({'set' if cred['set'] else 'NOT SET'})")
    return 0


def init_project(args: argparse.Namespace) -> int:
    """`ecvt init`: write a first ecvt.yaml from the folder's file names (M8-T2)."""
    from ecvt import init_config

    try:
        path, data = init_config.write(Path(args.dir), force=args.force,
                                        out=Path(args.out) if args.out else None)
    except (FileExistsError, OSError, ValueError) as exc:
        print(f"Not written: {exc}", file=sys.stderr)
        return 1
    found = ", ".join(f"{s['id']} ({s['type']})" for s in data["sources"])
    print(f"{path}: {len(data['sources'])} source(s): {found}")
    print("Everything is send_to_model: false. Fill the target's URL / auth env names, then: ecvt doctor")
    return 0


def run_doctor(args: argparse.Namespace) -> int:
    """`ecvt doctor`: check every source; stop when a database user can write (M8-T2)."""
    from ecvt import doctor, sources
    from ecvt.llm import load_env

    load_env()  # credentials may live in .env, like the API key
    try:
        project = sources.load(args.path)
    except sources.SourcesError as exc:
        print(f"Cannot use the config: {exc}", file=sys.stderr)
        return 1
    checks = doctor.run(project, env=os.environ, offline=args.offline)
    print(doctor.render(checks, project, as_json=args.json))
    return doctor.exit_code(checks)


def write_change(args: argparse.Namespace) -> int:
    """`ecvt change`: the typed change record of one change folder — by code, plus one
    model call for a decision or integration document (M6-T2)."""
    from ecvt.changes import ingest_change
    from ecvt.llm import StructuredCallError

    try:
        record = ingest_change(args.change_dir, root=Path.cwd(), read_documents=not args.no_model,
                               model=args.model)  # fmt: skip
        out = record.write(args.out or f"runs/change-{record.id}.json")
    except StructuredCallError as exc:
        print(exc.explain("Could not read the change"), file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError) as exc:
        print(f"Could not read the change: {exc}", file=sys.stderr)
        return 1
    counts = ", ".join(f"{k}={v}" for k, v in record.counts().items()) or "no items"
    diffed = "+".join(record.diffed) or "document only"
    cost = (record.usage or {}).get("cost_usd")
    print(f"{out}: {record.id} ({record.kind}; {diffed}): {counts}" + (f"; ${cost}" if cost is not None else ""))
    return 0


def write_impact(args: argparse.Namespace) -> int:
    """`ecvt impact`: walk the graph from what a change touches to the scenarios."""
    from ecvt.adapters import graph_before
    from ecvt.changes import ingest_change
    from ecvt.graph import GraphError
    from ecvt.impact import map_impact
    from ecvt.llm import StructuredCallError
    from ecvt.schema import read_scenarios_jsonl
    from ecvt.settings import ownership_map

    try:
        change_dir = Path(args.change)
        record = ingest_change(change_dir, root=Path.cwd(), read_documents=not args.no_model,
                               model=args.model)  # fmt: skip
        graph = _with_test_links(args, args.tests, lambda links: graph_before(
            record, spec=_spec_path(args.target), scenarios=args.scenarios, ownership=ownership_map(),
            root=Path.cwd(), tests=args.tests, test_links=links))  # fmt: skip
        impact = map_impact(record, graph, read_scenarios_jsonl(args.scenarios),
                            change_file=change_dir / "change.yaml", use_model=not args.no_model,
                            model=args.model, selection=args.selection)  # fmt: skip
        if args.knowledge is not None:  # after the model, by code: only ever raises untouched to rerun
            from agents.a09_knowledge.agent import Knowledge, hint_impact
            from ecvt.graph import SCHEMA_VERSION as GRAPH_SCHEMA
            from ecvt.settings import knowledge_path

            known = args.knowledge or knowledge_path()
            if not known:
                raise ValueError("--knowledge without a path needs knowledge.path in the settings")
            impact = hint_impact(impact, record, read_scenarios_jsonl(args.scenarios),
                                 Knowledge.read(known, graph_schema=GRAPH_SCHEMA), source=str(known))  # fmt: skip
        flow = bool(args.before_url or args.after_url)
        if flow and not (args.before_url and args.after_url):
            raise ValueError("--before-url and --after-url go together")
        flow_dir = Path(args.flow_dir or f"runs/change-{record.id}")
        into_flow = flow or bool(args.flow_dir)
        out = impact.write(args.out or (flow_dir / "impact.json" if into_flow else f"runs/impact-{record.id}.json"))
        counts = ", ".join(f"{k}={v}" for k, v in impact.counts().items())
        cost = (impact.usage or {}).get("cost_usd")
        print(f"{out}: {record.id} ({impact.mode}): {counts}" + (f"; ${cost}" if cost is not None else ""))
        if impact.model_error:  # a failed call, or a spend cap reached (M8-T10): the walk's answer stands
            print(f"      model: {impact.model_error[:300]}", file=sys.stderr)
        if impact.tests is not None:  # M8-T8: the project's own tests
            t = impact.tests.counts()
            print(f"      your tests: {t['affected']} affected, {t['unaffected']} unaffected, "
                  f"{t['unlinked']} unlinked; coverage gap: {t['coverage_gap']} changed element(s) no test reaches")  # fmt: skip
        if into_flow:
            graph.write(flow_dir / "graph.json")  # what the walk ran on, inferred links included (M6-T6)
        if flow:
            return _change_flow(args, record, impact, flow_dir)
        if into_flow:
            return _prediction_flow(args, record, impact, flow_dir)
    except StructuredCallError as exc:
        print(exc.explain("Could not map the impact"), file=sys.stderr)
        return 1
    except (StageError, GraphError, OSError, ValueError, KeyError) as exc:
        print(f"Could not map the impact: {exc}", file=sys.stderr)
        return 1
    return 0


def write_knowledge(args: argparse.Namespace) -> int:
    """`ecvt knowledge`: a09's signature statistics from past change flows ($0)."""
    from agents.a09_knowledge.agent import learn
    from ecvt.settings import knowledge_path

    flows: list[Path] = []
    for given in map(Path, args.flows):
        flows += [given] if (given / "impact.json").is_file() else sorted(p.parent for p in given.glob("*/regression.json"))
    try:
        knowledge = learn(flows)
        target = args.out or knowledge_path() or "runs/knowledge.json"
    except ValueError as exc:
        print(f"Could not learn: {exc}", file=sys.stderr)
        return 1
    if not knowledge.sources:
        print("No change flow with a replay (impact.json + regression.json) among the folders given.", file=sys.stderr)
        return 1
    out = knowledge.write(target)
    print(f"{out}: {len(knowledge.signatures)} signatures from {len(knowledge.changes)} changes "
          f"({len(knowledge.sources)} flows), graph schema {knowledge.graph_schema}")  # fmt: skip
    if knowledge.unpinned:
        print(f"      {len(knowledge.unpinned)} flow(s) kept no graph.json; taken as graph schema "
              f"{knowledge.graph_schema} (listed under `unpinned`)", file=sys.stderr)  # fmt: skip
    return 0


def _replay(args: argparse.Namespace, scenarios: str | Path, base_url: str, out_dir: Path) -> None:
    """One `ecvt run` of an existing set against one version; rules only unless --judge."""
    argv = ["run", "--target", args.target, "--scenarios", str(scenarios), "--base-url", base_url,
            "--out-dir", str(out_dir), "--model", args.model, *([] if args.judge else ["--no-judge"])]  # fmt: skip
    if run_chain(build_parser().parse_args(argv)) != 0:
        raise StageError(f"the replay against {base_url} did not finish")


def _route(args: argparse.Namespace, record: Any, impact: Any) -> Any:
    """The route of a change: the rules (ADR 0043). ADR 0053 removed the open-case
    check (`rules+check`): it asked a person where the rules routed right."""
    from agents.a01_manager.change_router import route_change

    return route_change(record, impact, router=getattr(args, "router", None) or "rules")


def _prediction_flow(args: argparse.Namespace, record: Any, impact: Any, flow_dir: Path) -> int:
    """`ecvt impact … --flow-dir` without URLs (M6-T5): the prediction as a flow — the
    change, the route, the scenario set and the graph beside the impact, nothing
    replayed — so the flow view, the Domain Map and `ecvt report <flow>` can read it."""
    import shutil

    record.write(flow_dir / "change.json")
    decision = _route(args, record, impact)
    decision.write(flow_dir / "route.json")
    shutil.copyfile(args.scenarios, flow_dir / "scenarios.jsonl")
    print(f"route: {decision.route} ({decision.router}): {decision.reason}")
    print(f"→ {flow_dir}/ (prediction only; `ecvt report {flow_dir}` writes the impact report)")
    return 0


def _change_flow(args: argparse.Namespace, record: Any, impact: Any, flow_dir: Path) -> int:
    """`ecvt impact ... --before-url --after-url` (M5-T6): change → impact → route →
    replay the set on both versions → a07's diff, and the delta if asked for."""
    from agents.a07_regression.agent import diff_runs, explain

    record.write(flow_dir / "change.json")
    decision = _route(args, record, impact)
    decision.write(flow_dir / "route.json")
    print(f"route: {decision.route} ({decision.router}): {decision.reason}")
    _replay(args, args.scenarios, args.before_url, flow_dir / "before")
    _replay(args, args.scenarios, args.after_url, flow_dir / "after")
    report = diff_runs(flow_dir / "before", flow_dir / "after",
                       impact=impact.model_dump(mode="json"), change=record.id)  # fmt: skip
    if args.explain:
        report = explain(report, document=record.document, model=args.model)
    report.write(flow_dir / "regression.json")
    counts = ", ".join(f"{k}={v}" for k, v in report.counts.items())
    print(f"regression: {counts}" + ("; ALARM: something newly fails" if report.alarm else ""))
    if args.delta and decision.route == "generate_delta":
        from agents.a03_scenario_generator.delta import generate_delta
        from ecvt.schema import read_scenarios_jsonl

        after_spec = {s.id: s.path for s in record.sources}.get("contract_after") or _spec_path(args.target)
        delta, _ = generate_delta(spec_path=after_spec, target=args.target, record=record, impact=impact,
                                  existing=read_scenarios_jsonl(args.scenarios), focus=decision.delta_focus,
                                  model=args.model)  # fmt: skip
        delta_path = write_scenarios_jsonl(flow_dir / "delta.jsonl", delta)
        _replay(args, delta_path, args.after_url, flow_dir / "delta")
        meta_path = flow_dir / "delta" / "run.json"  # M7-T0b: the delta's categories beside its run
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
        meta["delta_categories"] = {k: v for k, v in delta.category_counts().items() if v}
        meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        print(f"delta: {len(delta.scenarios)} new scenarios → {flow_dir / 'delta'}/")
    print(f"→ {flow_dir}/")
    return 0


def write_regression(args: argparse.Namespace) -> int:
    """`ecvt regression`: a07's diff of two replays of one scenario set."""
    from agents.a07_regression.agent import diff_runs, explain
    from ecvt.llm import StructuredCallError

    try:
        impact = json.loads(Path(args.impact).read_text(encoding="utf-8")) if args.impact else None
        report = diff_runs(args.before, args.after, impact=impact)
        if args.explain:
            if not args.change:
                raise ValueError("--explain needs --change: the document is what explains")
            from ecvt.changes import ingest_change

            report = explain(report, document=ingest_change(args.change).document, model=args.model)
        out = report.write(args.out or Path(args.after) / "regression.json")
    except StructuredCallError as exc:
        print(exc.explain("Could not explain the regression"), file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError) as exc:
        print(f"Could not compare the runs: {exc}", file=sys.stderr)
        return 1
    counts = ", ".join(f"{k}={v}" for k, v in report.counts.items())
    print(f"{out}: {counts}" + ("; ALARM: something newly fails" if report.alarm else ""))
    return 2 if report.alarm and args.fail_on_alarm else 0


def write_route(args: argparse.Namespace) -> int:
    """`ecvt route`: the change router over a change and its impact (ADR 0043)."""
    from ecvt.changes import ingest_change
    from ecvt.impact import ImpactRecord
    from ecvt.llm import StructuredCallError

    try:
        record = ingest_change(args.change)
        impact = ImpactRecord.model_validate_json(Path(args.impact).read_text(encoding="utf-8"))
        if impact.change != record.id:
            raise ValueError(f"{args.impact} is the impact of {impact.change}, not {record.id}")
        decision = _route(args, record, impact)
        out = decision.write(args.out or f"runs/route-{record.id}.json")
    except StructuredCallError as exc:
        print(exc.explain("Could not route the change"), file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError) as exc:
        print(f"Could not route the change: {exc}", file=sys.stderr)
        return 1
    print(f"{out}: {record.id} → {decision.route} ({decision.router}): {decision.reason}")
    return 0


def write_delta(args: argparse.Namespace) -> int:
    """`ecvt delta`: a03's delta mode for a change the router sent to generate_delta."""
    from agents.a01_manager.change_router import RouteDecision
    from agents.a03_scenario_generator.delta import generate_delta
    from ecvt.changes import ingest_change
    from ecvt.impact import ImpactRecord
    from ecvt.llm import StructuredCallError
    from ecvt.schema import read_scenarios_jsonl

    try:
        record = ingest_change(args.change, root=Path.cwd())
        impact = ImpactRecord.model_validate_json(Path(args.impact).read_text(encoding="utf-8"))
        route = RouteDecision.model_validate_json(Path(args.route).read_text(encoding="utf-8"))
        if {impact.change, route.change} != {record.id}:
            raise ValueError(f"impact ({impact.change}) and route ({route.change}) must be of {record.id}")
        if route.route != "generate_delta":
            print(f"{record.id}: route is {route.route}; nothing to generate.")
            return 0
        after = {s.id: s.path for s in record.sources}.get("contract_after") or _spec_path(args.target)
        delta, result = generate_delta(
            spec_path=after, target=args.target, record=record, impact=impact,
            existing=read_scenarios_jsonl(args.scenarios), focus=route.delta_focus,
            count=args.count, model=args.model,
        )  # fmt: skip
        out = write_scenarios_jsonl(args.out or f"runs/delta-{record.id}.jsonl", delta)
    except StructuredCallError as exc:
        print(exc.explain("Could not generate the delta"), file=sys.stderr)
        return 1
    except (StageError, OSError, ValueError, KeyError) as exc:
        print(f"Could not generate the delta: {exc}", file=sys.stderr)
        return 1
    counts = ", ".join(f"{k}={v}" for k, v in delta.category_counts().items() if v)
    cost = result.usage.as_dict().get("cost_usd")
    print(f"{out}: {len(delta.scenarios)} new scenarios for {record.id} ({counts})"
          + (f"; ${cost}" if cost is not None else ""))  # fmt: skip
    return 0


def write_impact_report(args: argparse.Namespace) -> int:
    """`ecvt report <flow>`: a08's Dev, QA and Business impact reports (M6-T5)."""
    from agents.a08_reporting.report import write_impact_reports
    from ecvt.llm import StructuredCallError

    try:
        written, report = write_impact_reports(args.run_dir, lang=args.lang, use_model=not args.no_model,
                                               model=args.model)  # fmt: skip
    except StructuredCallError as exc:
        print(exc.explain("Could not write the impact report"), file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError) as exc:
        print(f"Could not write the impact report: {exc}", file=sys.stderr)
        return 1
    for path in written:
        print(path)
    cost = (report.get("usage") or {}).get("cost_usd")
    c = report["facts"]["counts"]
    print(f"update={c['update']} rerun={c['rerun']} ask={c['ask']} new={c['new']} missed={c['missed']}"
          f" · prose: {report['prose_by'] or 'code'} ({report['lang']})" + (f"; ${cost}" if cost else ""))  # fmt: skip
    return 0


def audit_command(args: argparse.Namespace) -> int:
    """`ecvt audit show <run>` and `ecvt audit export` (M8-T7, ADR 0046)."""
    if args.audit_command == "show":
        path = Path(args.run)
        path = path / audit.AUDIT_FILE if path.is_dir() else path
        if not path.is_file():
            print(f"No audit file at {path}", file=sys.stderr)
            return 1
        rows = audit.show(path)
        print("\n".join(rows))
        return 0 if audit.verify(path).ok else 1
    if not audit.find(Path(args.root)):
        print(f"No audit.jsonl under {args.root}", file=sys.stderr)
        return 1
    try:
        text = audit.export(Path(args.root), since=args.since, fmt=args.format)
    except audit.AuditBroken as exc:
        print(f"Refused: {exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"--since: {exc}", file=sys.stderr)
        return 2
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
        print(f"{text.count(chr(10)) - (args.format == 'csv')} event(s) → {args.output}")
    else:
        sys.stdout.write(text)
    return 0


def _budget_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--max-usd", type=float, help="Model spend cap for this command; reached, the model is off "
                        "and the walk goes on (M8-T10). Lowers ecvt.yaml's budget.run_max_usd.")  # fmt: skip


def _test_args(parser: argparse.ArgumentParser, model: bool = True) -> None:
    """The project's own tests (M8-T8, ADR 0051)."""
    parser.add_argument("--tests", nargs="+", help="Existing tests: pytest .py, xUnit .cs, Postman collections, "
                        "or folders of them. Each becomes a test node linked to what it calls.")  # fmt: skip
    parser.add_argument("--link-tests-with-model", action="store_true",
                        help="Send the tests code could not link to one strict a02 call (quoted links, capped).")  # fmt: skip
    if model:
        parser.add_argument("--model", default=DEFAULT_SUBAGENT_MODEL, help="For --link-tests-with-model.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ecvt", description="ECVT — AI Quality Engineering.")
    sub = parser.add_subparsers(dest="command")

    report = sub.add_parser(
        "report",
        help="Write a run's Dev and Business reports, or a change flow's Dev, QA and Business "
        "impact reports (a08, M6-T5); Markdown + HTML.",
    )
    report.add_argument("run_dir", help="A run directory (`ecvt run`) or a change flow (`ecvt impact --flow-dir`).")
    impact_report = report.add_argument_group("impact report", "for a change flow only")
    impact_report.add_argument("--lang", default="en",
                               help="Language of the written prose and labels: en, tr, … (ADR 0036).")  # fmt: skip
    impact_report.add_argument("--no-model", action="store_true",
                               help="Prose by code: counts and before → after, no model call.")  # fmt: skip
    impact_report.add_argument("--model", default=DEFAULT_SUBAGENT_MODEL, help="For the prose (one call).")

    serve = sub.add_parser(
        "serve", help="HTTP trigger for n8n: POST /runs starts `ecvt run` (M3-T5)."
    )
    serve.add_argument("--host", default="127.0.0.1", help="Loopback unless a token is set.")
    serve.add_argument("--port", type=int, default=8090)
    serve.add_argument("--base-url", default=DEFAULT_BASE_URL, help="Where the target runs.")
    serve.add_argument("--flows-root", type=Path, default=None,
                       help="Where change flows live (runs/change-<id>/); default: runs/ in the repo.")  # fmt: skip

    graph = sub.add_parser(
        "graph", help="Write the target's domain graph, graph.json (ADR 0028, M5-T2b)."
    )
    graph.add_argument("--target", default="examples/wallet-api", help="Folder with openapi.json.")
    graph.add_argument("--config", help="Settings file (default: <target>/config.yaml if present).")
    graph.add_argument("--scenarios", help="A scenarios.jsonl whose dependencies to add.")
    graph.add_argument("--schema", nargs="+", help="DDL (.sql) or Alembic (.py) files, applied in order; "
                       "views, procedures, functions and triggers in them become nodes (M8-T9).")
    graph.add_argument("--flags", nargs="+", help="Feature-flag files (flagd, or a top-level `flags:`).")
    graph.add_argument("--schedules", nargs="+", help="Scheduled jobs: a crontab, Kubernetes CronJob YAML, "
                       "or a top-level `schedules:` file.")
    graph.add_argument("--docs", nargs="+", help="Decision records (Markdown): sections and what they name.")
    graph.add_argument("--integration-docs", nargs="+", help="Integration documents, read the same way.")
    graph.add_argument("--ownership", help="Ownership map (YAML; default: ownership.map in the settings, ADR 0042).")
    graph.add_argument("--sources", help="Read the inputs from an ecvt.yaml access layer instead (ADR 0045).")
    graph.add_argument("-o", "--out", default="runs/graph.json", help="Where to write the graph.")
    _test_args(graph)
    _budget_arg(graph)

    srcs = sub.add_parser("sources", help="List what ecvt.yaml lets ECVT read; env names, never values (ADR 0045).")
    srcs.add_argument("path", nargs="?", default="ecvt.yaml", help="ecvt.yaml, or its folder.")
    srcs.add_argument("--json", action="store_true", help="Machine-readable output.")

    init = sub.add_parser("init", help="Write a first ecvt.yaml from the project folder (M8-T2).")
    init.add_argument("dir", nargs="?", default=".", help="The project folder (default: here).")
    init.add_argument("--force", action="store_true", help="Replace an existing ecvt.yaml.")
    init.add_argument("--out", metavar="FILE", help="Write the config here instead of <dir>/ecvt.yaml; its paths "
                      "are then relative to FILE's folder, and nothing is written inside <dir>.")  # fmt: skip

    doc = sub.add_parser("doctor", help="Check every source in ecvt.yaml; stops if a DB user can write (M8-T2).")
    doc.add_argument("path", nargs="?", default="ecvt.yaml", help="ecvt.yaml, or its folder.")
    doc.add_argument("--offline", action="store_true", help="No network, no database connection.")
    doc.add_argument("--json", action="store_true", help="Machine-readable output.")

    change = sub.add_parser(
        "change", help="Diff a change folder into a typed change record (ADR 0027, 0033)."
    )
    change.add_argument("change_dir", help="A folder with change.yaml.")
    change.add_argument("-o", "--out", help="Where to write it (default: runs/change-<id>.json).")
    change.add_argument("--no-model", action="store_true",
                        help="Leave a decision or integration document unread (no call).")  # fmt: skip
    change.add_argument("--model", default=None, help="For reading a decision or integration document.")
    _budget_arg(change)

    impact = sub.add_parser(
        "impact", help="Map a change to the scenarios it invalidates or re-runs (M5-T4)."
    )
    impact.add_argument("--change", required=True, help="A change folder with change.yaml.")
    impact.add_argument("--scenarios", required=True, help="The scenario set (scenarios.jsonl).")
    impact.add_argument("--target", default="examples/wallet-api", help="The system before the change.")
    impact.add_argument(
        "--no-model", action="store_true", help="Rules and walk only: the document is not read."
    )
    impact.add_argument("--model", default=DEFAULT_SUBAGENT_MODEL, help="For the link and interpret calls.")
    impact.add_argument("--selection", choices=("model", "hybrid"), default="model",
                        help="hybrid: the model only filters the walk's candidates, quoting why (M7-T1b).")  # fmt: skip
    impact.add_argument("-o", "--out", help="Where to write it (default: runs/impact-<id>.json).")
    _test_args(impact, model=False)
    _budget_arg(impact)
    impact.add_argument("--knowledge", nargs="?", const="", help="a09's knowledge.json: past changes may raise the "
                        "model's untouched to rerun (ADR 0041); this change is left out of it. Without a path: "
                        "knowledge.path in the settings. Refused if learned on another graph schema (ADR 0051).")  # fmt: skip
    flow = impact.add_argument_group(
        "whole flow (M5-T6)", "with both URLs: route, replay the set on both versions, a07's diff"
    )
    flow.add_argument("--before-url", help="Where the system before the change runs.")
    flow.add_argument("--after-url", help="Where the system after the change runs.")
    flow.add_argument("--router", choices=("rules",),
                      help="The rules (ADR 0043); ADR 0053 removed rules+check.")  # fmt: skip
    flow.add_argument("--judge", action="store_true", help="Grade the replays with the judge too.")
    flow.add_argument("--explain", action="store_true", help="a07 explains the changes (one call).")
    flow.add_argument("--delta", action="store_true", help="Generate and run the delta if routed so.")
    flow.add_argument("--flow-dir", help="Where everything goes (default: runs/change-<id>/). Without "
                      "the URLs: the prediction alone (impact, change, route, the set) for `ecvt report`.")  # fmt: skip

    regression = sub.add_parser(
        "regression", help="Diff two replays of one scenario set, per scenario (a07, M5-T6)."
    )
    regression.add_argument("--before", required=True, help="Run directory before the change.")
    regression.add_argument("--after", required=True, help="Run directory after the change.")
    regression.add_argument("--impact", help="impact.json, to compare prediction with observation.")
    regression.add_argument("--change", help="The change folder (needed for --explain).")
    regression.add_argument("--explain", action="store_true", help="One model call: why it changed.")
    regression.add_argument("--fail-on-alarm", action="store_true", help="Exit 2 if anything newly fails.")
    regression.add_argument("--model", default=DEFAULT_SUBAGENT_MODEL)
    _budget_arg(regression)
    regression.add_argument("-o", "--out", help="Default: <after>/regression.json.")

    knowledge = sub.add_parser(
        "knowledge", help="Learn from past change flows which links changed a replay (a09, M7-T1)."
    )
    knowledge.add_argument("flows", nargs="+", help="Change flow folders (with regression.json), or "
                           "folders holding them (runs/).")  # fmt: skip
    knowledge.add_argument("-o", "--out", help="Where to write it (default: knowledge.path in the settings, "
                           "else runs/knowledge.json).")  # fmt: skip

    route = sub.add_parser(
        "route", help="Route a change: rerun_only, generate_delta or ask_human (M5-T4a)."
    )
    route.add_argument("--change", required=True, help="A change folder with change.yaml.")
    route.add_argument("--impact", required=True, help="The impact.json `ecvt impact` wrote.")
    route.add_argument("--router", choices=("rules",), default="rules",
                       help="The rules (ADR 0043); ADR 0053 removed rules+check.")  # fmt: skip
    route.add_argument("-o", "--out", help="Where to write it (default: runs/route-<id>.json).")

    delta = sub.add_parser(
        "delta", help="Generate new edge cases for what a change touched (a03 delta, M5-T5)."
    )
    delta.add_argument("--change", required=True, help="A change folder with change.yaml.")
    delta.add_argument("--impact", required=True, help="The impact.json `ecvt impact` wrote.")
    delta.add_argument("--route", required=True, help="The route.json `ecvt route` wrote.")
    delta.add_argument("--scenarios", required=True, help="The existing scenario set.")
    delta.add_argument("--target", default="examples/wallet-api", help="The system before the change.")
    delta.add_argument("--count", type=int, default=6, help="How many new scenarios.")
    delta.add_argument("--model", default=DEFAULT_SUBAGENT_MODEL)
    delta.add_argument("-o", "--out", help="Where to write it (default: runs/delta-<id>.jsonl).")

    aud = sub.add_parser("audit", help="Read a run's audit.jsonl, or export them all (M8-T7, ADR 0046).")
    aud_sub = aud.add_subparsers(dest="audit_command", required=True)
    show = aud_sub.add_parser("show", help="Check one run's hash chain and list its events.")
    show.add_argument("run", help="A run directory, or its audit.jsonl.")
    exp = aud_sub.add_parser("export", help="Every audit line under a folder; refuses if a chain is broken.")
    exp.add_argument("root", nargs="?", default="artifacts", help="Folder searched for audit.jsonl files.")
    exp.add_argument("--since", help="Only events at or after this ISO date or time (UTC if no zone).")
    exp.add_argument("--format", choices=("jsonl", "csv"), default="jsonl")
    exp.add_argument("-o", "--output", help="Write here instead of stdout.")

    pr = sub.add_parser("pr", add_help=False, help="Continuous validation on a pull request: prepare, delta, "
                        "finish, summary (M7-T3; `ecvt pr --help`). What `action.yml` runs (M8-T11).")  # fmt: skip
    pr.add_argument("pr_args", nargs=argparse.REMAINDER)

    run = sub.add_parser("run", help="Generate, execute and score against a target.")
    _budget_arg(run)
    run.add_argument(
        "--target",
        default="examples/wallet-api",
        help="Target directory holding openapi.json, or the spec file itself.",
    )
    run.add_argument("--base-url", default=DEFAULT_BASE_URL, help="Where the target is running.")
    run.add_argument("--out-dir", default="artifacts", help="Where to write the three files.")
    run.add_argument("--environment", choices=("dev", "staging", "prod"),
                     help="Default: the target source's environment in <target>/ecvt.yaml, else dev. "
                     "prod sends only GET / HEAD / OPTIONS (M8-T4).")  # fmt: skip
    run.add_argument("--allow-prod-writes", metavar="REASON",
                     help="Let a prod run write; the reason goes to the run's audit.jsonl.")  # fmt: skip
    run.add_argument("--rate-limit", type=float, metavar="PER_S",
                     help="Requests per second (default: ecvt.yaml, else dev none, staging 20, prod 5).")  # fmt: skip
    run.add_argument("--kill-file", help="While this file exists nothing is sent "
                     "(default: $ECVT_KILL_FILE, else <out-dir>/STOP).")  # fmt: skip
    run.add_argument(
        "--timestamped",
        action="store_true",
        help="Write to <out-dir>/runs/<UTC timestamp>/ instead of <out-dir>/.",
    )
    run.add_argument("--model", default=DEFAULT_SUBAGENT_MODEL)
    run.add_argument(
        "--scenario-model",
        help="Model for scenario generation (a03) only; the judge keeps --model (M4-T5).",
    )
    run.add_argument("--per-category", type=int, default=2)
    run.add_argument("--timeout", type=float, default=10.0)
    run.add_argument("--scenarios", help="Reuse an existing scenarios.jsonl instead of generating.")
    run.add_argument(
        "--no-judge", action="store_true", help="Rules only — no model call while scoring."
    )
    run.add_argument(
        "--max-parallel",
        type=int,
        default=DEFAULT_JUDGE_PARALLEL,
        help="Judgements in flight at once.",
    )
    run.add_argument(
        "--report",
        action="store_true",
        help="Also write the Dev + Business reports and, with a baseline, report.md (catch rate).",
    )
    run.add_argument(
        "--manager",
        action="store_true",
        help="Route the run through the Manager (M2): intent, plan, then all four stages.",
    )
    run.add_argument(
        "--manager-mode",
        choices=("planner", "agent"),
        default="planner",
        help="planner: one model call labels the request, code runs the stages (ADR 0020). "
        "agent: the Agent SDK loop delegates each stage (M2).",
    )
    run.add_argument(
        "--manager-model",
        default=DEFAULT_MANAGER_MODEL,
        help="Model the planner labels the request with (ECVT_MANAGER_MODEL).",
    )
    run.add_argument(
        "--plugin",
        default="rest_api",
        help="Plugin that executes the scenarios (a directory under plugins/).",
    )
    run.add_argument(
        "--max-budget", type=float, default=2.0, help="USD cap on the Manager's own turns."
    )
    run.add_argument(
        "--status-file",
        help="Keep the current step in this JSON file while the run goes (`ecvt serve` reads it).",
    )
    run.add_argument(
        "--record",
        action="store_true",
        help=f"Write the report and append a row to {TREND_DOC.name}. Implies --report.",
    )
    return parser


def egress_rules(args: argparse.Namespace) -> dict[str, Any]:
    """The egress session of one command (M8-T3): no model at all under --no-model; the
    strictest `send_to_model` of the target's ecvt.yaml sources; egress.jsonl beside the
    command's output."""
    from ecvt import egress
    from ecvt.sources import SourcesError, load

    policy, ids = "true", []
    target = getattr(args, "target", None)
    if target and (Path(target) / "ecvt.yaml").is_file():
        try:
            policy, ids = egress.policy_of(load(Path(target) / "ecvt.yaml"))
        except SourcesError:
            policy = "false"  # an ecvt.yaml that does not parse sends nothing
    where = next((getattr(args, k) for k in ("flow_dir", "out_dir", "run_dir") if getattr(args, k, None)), None)
    if where is None and getattr(args, "out", None):
        where = Path(args.out).parent
    return {"allow_model": not getattr(args, "no_model", False), "policy": policy, "sources": ids,
            "log_path": Path(where or "runs") / egress.LOG_FILE}  # fmt: skip


def budget_rules(args: argparse.Namespace) -> dict[str, Any]:
    """The spend caps of one command (M8-T10): `budget:` in the target's ecvt.yaml, and
    `--max-usd`, which sets the run cap or lowers the file's. The day ledger is
    `budget.ledger` beside ecvt.yaml, else runs/budget-ledger.jsonl."""
    from ecvt.budget import LEDGER_FILE
    from ecvt.sources import SourcesError, load

    cap = getattr(args, "max_usd", None)
    rules: dict[str, Any] = {"run_max_usd": cap, "ledger": Path("runs") / LEDGER_FILE}
    target = getattr(args, "target", None)
    file = Path(target) / "ecvt.yaml" if target else None
    if file is not None and file.is_file():
        try:
            config = load(file).config
        except SourcesError:
            return rules  # egress_rules already sends nothing for it
        b = config.budget
        rules["project"] = config.project
        if b is not None:
            caps = [c for c in (cap, b.run_max_usd) if c is not None]
            rules["run_max_usd"] = min(caps) if caps else None
            rules["day_max_usd"] = b.day_max_usd
            if b.ledger:
                rules["ledger"] = file.parent / b.ledger
    return rules


def main(argv: list[str] | None = None) -> int:
    from ecvt import budget, egress

    load_env()
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["pr"]:  # its own parser: `ecvt pr --repo R prepare …` (options before the step)
        from ecvt.pr_impact import main as pr_main

        return pr_main(argv[1:])
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        caps = budget_rules(args)
    except ValueError as exc:
        print(f"budget: {exc}", file=sys.stderr)
        return 2
    with egress.session(**egress_rules(args)), budget.session(**caps):
        return dispatch(parser, args)


def dispatch(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    if args.command == "report":
        if (Path(args.run_dir) / "impact.json").is_file():
            return write_impact_report(args)
        from ecvt.audience_reports import write_reports

        if args.lang != "en" or args.no_model:
            print("--lang and --no-model are for a change flow's impact report", file=sys.stderr)
            return 1
        try:
            written = write_reports(args.run_dir)
        except (OSError, ValueError) as exc:
            print(f"Could not write the reports: {exc}", file=sys.stderr)
            return 1
        for path in written:
            print(path)
        return 0

    if args.command == "serve":
        from ecvt.trigger_server import serve

        load_env()
        try:
            return serve(args.host, args.port, args.base_url, args.flows_root)
        except (OSError, ValueError) as exc:
            print(f"Could not start: {exc}", file=sys.stderr)
            return 1

    if args.command == "graph":
        return write_graph(args)

    if args.command == "audit":
        return audit_command(args)

    if args.command == "sources":
        return list_sources(args)

    if args.command == "init":
        return init_project(args)

    if args.command == "doctor":
        return run_doctor(args)

    if args.command == "change":
        return write_change(args)

    if args.command == "impact":
        return write_impact(args)

    if args.command == "route":
        return write_route(args)

    if args.command == "knowledge":
        return write_knowledge(args)

    if args.command == "delta":
        return write_delta(args)

    if args.command == "regression":
        return write_regression(args)

    if args.command != "run":
        parser.print_help()
        return 1

    if args.manager and (ignored := unsupported_with_manager(parser, args)):
        print(
            f"--manager cannot honour {', '.join(ignored)}. "
            "Drop the flag, or run the fixed chain without --manager.",
            file=sys.stderr,
        )
        return 2

    try:
        return run_via_manager(args) if args.manager else run_chain(args)
    except StageError as exc:
        print(f"\nStopped: {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f"\nStopped: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
