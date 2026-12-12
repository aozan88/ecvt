"""M8-T7 (ADR 0046): every run writes an append-only, hash-chained `audit.jsonl` —
trigger, sources, egress pointers, decisions, outputs and one cost line per model call —
with hashes, ids and pointers only. `ecvt audit show | export` verify the chain first;
retention removes whole files and says so. Offline, $0."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from ecvt import audit, egress, run_safety
from ecvt.audit import GENESIS, AuditLog, model_usage, verify
from ecvt.llm import StructuredCallError, structured_call
from ecvt.sources import SourcesError, load

TOKEN = "sk-ant-" + "api03-" + "x" * 40
BASE = "http://api.test"


def _log(tmp_path: Path, n: int = 3) -> AuditLog:
    log = AuditLog(tmp_path / "audit.jsonl", run_id="r1")
    for i in range(n):
        log.append("output", path=f"f{i}.json", sha256="a" * 64)
    return log


def _lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


# ------------------------------------------------------------------ chain


def test_each_line_carries_ts_run_seq_and_the_previous_lines_hash(tmp_path):
    log = _log(tmp_path)
    lines = _lines(log.path)
    assert [x["seq"] for x in lines] == [0, 1, 2]
    assert lines[0]["prev"] == GENESIS
    assert [x["prev"] for x in lines[1:]] == [x["hash"] for x in lines[:-1]]
    assert all(x["run_id"] == "r1" and x["ts"] for x in lines)
    assert verify(log.path).ok and verify(log.path).lines == 3


def test_an_edited_line_breaks_the_chain_where_it_was_edited(tmp_path):
    log = _log(tmp_path)
    rows = log.path.read_text().splitlines()
    rows[1] = rows[1].replace("f1.json", "f9.json")
    log.path.write_text("\n".join(rows) + "\n")
    verdict = verify(log.path)
    assert not verdict.ok and verdict.line_no == 2 and "changed" in verdict.reason


def test_a_removed_line_breaks_the_chain_on_the_next_one(tmp_path):
    log = _log(tmp_path)
    rows = log.path.read_text().splitlines()
    log.path.write_text("\n".join([rows[0], rows[2]]) + "\n")
    verdict = verify(log.path)
    assert not verdict.ok and verdict.line_no == 2 and "removed" in verdict.reason


def test_reopening_a_file_continues_its_chain(tmp_path):
    _log(tmp_path, 2)
    again = AuditLog(tmp_path / "audit.jsonl", run_id="r2")
    again.append("end", status="completed", exit_code=0)
    lines = _lines(again.path)
    assert lines[-1]["seq"] == 2 and lines[-1]["run_id"] == "r2" and verify(again.path).ok


def test_only_known_events_and_decision_labels_are_written(tmp_path):
    log = AuditLog(tmp_path / "audit.jsonl", run_id="r")
    with pytest.raises(ValueError, match="unknown audit event"):
        log.append("prompt", text="x")
    with pytest.raises(ValueError, match="decision label"):
        log.append("decision", subject="s", decision="pass", label="guess")
    for label in ("walk", "model", "rule", "hint", "human"):
        log.append("decision", subject="s", decision="pass", label=label, evidence="scores.jsonl#L1")
    assert verify(log.path).ok


def test_no_content_credentials_are_masked_and_long_text_becomes_its_hash(tmp_path):
    log = AuditLog(tmp_path / "audit.jsonl", run_id="r")
    long = "a source paragraph " * 40
    log.append("prod_write_override", reason=f"key {TOKEN}", note=long, nested={"t": [long]})
    raw = log.path.read_text()
    (line,) = _lines(log.path)
    assert TOKEN not in raw and "[REDACTED" in line["reason"]
    assert "source paragraph" not in raw
    assert line["note"] == {"sha256": hashlib.sha256(long.encode()).hexdigest(), "chars": len(long)}
    assert line["nested"]["t"][0]["chars"] == len(long)


def test_threads_append_without_breaking_the_chain(tmp_path):
    log = AuditLog(tmp_path / "audit.jsonl", run_id="r")
    threads = [threading.Thread(target=lambda: [log.append("cost", n=i) for i in range(20)]) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert verify(log.path).ok and verify(log.path).lines == 80


# ------------------------------------------------------------------ show / export


def test_show_lists_the_events_and_export_writes_jsonl_and_csv(tmp_path):
    (tmp_path / "runs" / "a").mkdir(parents=True)
    (tmp_path / "runs" / "b").mkdir(parents=True)
    _log(tmp_path / "runs" / "a", 2)
    AuditLog(tmp_path / "runs" / "b" / "audit.jsonl", run_id="r2").append("end", status="failed", exit_code=1)
    rows = audit.show(tmp_path / "runs" / "a" / "audit.jsonl")
    assert "chain intact (2 lines)" in rows[0] and "output" in rows[1] and "f0.json" in rows[1]

    lines = [json.loads(x) for x in audit.export(tmp_path).splitlines()]
    assert len(lines) == 3 and {x["file"] for x in lines} == {"runs/a/audit.jsonl", "runs/b/audit.jsonl"}
    table = list(csv.DictReader(io.StringIO(audit.export(tmp_path, fmt="csv"))))
    assert len(table) == 3 and tuple(table[0]) == audit.CSV_COLUMNS
    assert json.loads(table[0]["fields"])["path"] == "f0.json"


def test_export_filters_by_since(tmp_path):
    _log(tmp_path, 2)
    tomorrow = (datetime.now(UTC) + timedelta(days=1)).date().isoformat()
    assert audit.export(tmp_path, since=tomorrow) == ""
    assert len(audit.export(tmp_path, since="2020-01-01").splitlines()) == 2


def test_export_refuses_a_broken_chain(tmp_path):
    log = _log(tmp_path)
    log.path.write_text(log.path.read_text().replace("f2.json", "fX.json"))
    with pytest.raises(audit.AuditBroken, match="line 3"):
        audit.export(tmp_path)


# ------------------------------------------------------------------ retention


def _aged(path: Path, days: int) -> None:
    lines = _lines(path)
    old = (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="milliseconds")
    rows, prev = [], GENESIS
    for line in lines:  # rebuild a valid chain with old timestamps
        line.update(ts=old, prev=prev)
        line["hash"] = audit.line_hash(line)
        prev = line["hash"]
        rows.append(json.dumps(line, sort_keys=True))
    path.write_text("\n".join(rows) + "\n")


def test_prune_removes_whole_old_files_and_records_it(tmp_path):
    for name in ("old", "new", "current"):
        (tmp_path / "runs" / name).mkdir(parents=True)
        _log(tmp_path / "runs" / name, 1)
    _aged(tmp_path / "runs" / "old" / "audit.jsonl", 40)
    _aged(tmp_path / "runs" / "current" / "audit.jsonl", 40)
    current = AuditLog(tmp_path / "runs" / "current" / "audit.jsonl", run_id="now")
    gone = audit.prune(tmp_path, 30, current)
    assert [p.parent.name for p in gone] == ["old"]
    assert (tmp_path / "runs" / "new" / "audit.jsonl").is_file()
    prune = _lines(current.path)[-1]
    assert prune["event"] == "prune" and prune["retention_days"] == 30
    assert prune["removed"][0]["file"] == "runs/old/audit.jsonl" and prune["removed"][0]["run_ids"] == ["r1"]
    assert verify(current.path).ok
    assert audit.prune(tmp_path, 30, current) == [] and _lines(current.path)[-1]["seq"] == prune["seq"]


def test_retention_days_comes_from_ecvt_yaml(tmp_path):
    base = "version: 1\nproject: p\nsources: []\n"
    (tmp_path / "ecvt.yaml").write_text(base)
    assert audit.retention_days(str(tmp_path)) is None
    (tmp_path / "ecvt.yaml").write_text(base + "audit:\n  retention_days: 90\n")
    assert audit.retention_days(str(tmp_path)) == 90
    (tmp_path / "ecvt.yaml").write_text(base + "audit:\n  retention_days: 0\n")
    with pytest.raises(SourcesError):
        load(tmp_path / "ecvt.yaml")


# ------------------------------------------------------------------ trigger


@pytest.mark.parametrize(
    ("env", "status_file", "by"),
    [
        ({}, None, "cli"),
        ({}, "status.json", "page"),
        ({"GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "pull_request"}, None, "pr"),
        ({"GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "push"}, None, "ci"),
        ({"ECVT_TRIGGER": "watcher", "GITHUB_ACTIONS": "true"}, None, "watcher"),
        ({"ECVT_TRIGGER": "anything"}, None, "cli"),
    ],
)
def test_the_trigger_says_who_or_what_started_the_run(env, status_file, by):
    assert audit.trigger_of(env, status_file) == by


def test_a_prod_write_override_joins_the_runs_chain(tmp_path):
    (tmp_path / "ecvt.yaml").write_text("version: 1\nproject: p\nsources:\n  - id: api\n    type: target\n"
                                        f"    base_url: {BASE}\n    environment: prod\n")  # fmt: skip
    ra = audit.RunAudit.open(tmp_path / "out", "r1", via="chain", target=str(tmp_path), plugin="rest_api")
    try:
        run_safety.build(base_url=BASE, target_dir=tmp_path, out_dir=tmp_path / "out", allow_prod_writes="hotfix")
    finally:
        audit.activate(None)
    events = [x["event"] for x in _lines(ra.log.path)]
    assert events == ["trigger", "source", "prod_write_override"] and verify(ra.log.path).ok


# ------------------------------------------------------------------ cost


TOOL = {"name": "grade", "input_schema": {"type": "object", "properties": {}}}


class Client:
    def __init__(self, answers: list[dict[str, Any]]) -> None:
        self.answers = list(answers)
        self.messages = self

    def create(self, **kwargs: Any) -> Any:
        block = SimpleNamespace(type="tool_use", name="grade", input=self.answers.pop(0), id="t")
        usage = SimpleNamespace(input_tokens=100, output_tokens=10, cache_read_input_tokens=0,
                                cache_creation_input_tokens=0)  # fmt: skip
        return SimpleNamespace(content=[block], usage=usage, stop_reason="tool_use")


def _need(d: dict[str, Any]) -> dict[str, Any]:
    if "ok" not in d:
        raise ValueError("missing ok")
    return d


def test_every_model_call_counts_failed_attempts_and_other_threads_included(tmp_path):
    audit.LEDGER.reset()
    structured_call(system="s", user="u", tool=TOOL, validate=_need, model="claude-haiku-5-5",
                    client=Client([{}, {"ok": True}]))  # fmt: skip
    # A stage thread the Manager gave up on still spends; its calls count too.
    def orphan() -> None:
        with pytest.raises(StructuredCallError):
            structured_call(system="s", user="u", tool=TOOL, validate=_need, model="claude-haiku-5-5",
                            client=Client([{}]), max_attempts=1)  # fmt: skip
    t = threading.Thread(target=orphan)
    t.start()
    t.join()
    usage = model_usage()
    row = usage["by_model"]["claude-haiku-5-5"]
    assert row["calls"] == 3 and row["input_tokens"] == 300 and row["total_tokens"] == 330
    assert [c["attempt"] for c in audit.LEDGER.calls] == [1, 2, 1]
    assert usage["cost_usd"] == audit.LEDGER.total_usd()


def test_agent_mode_keeps_the_managers_session_apart_and_planner_mode_is_not_counted_twice():
    audit.LEDGER.reset()
    audit.LEDGER.add("generate", "claude-haiku-5-5", 1, {"input_tokens": 10, "output_tokens": 5,
                                                          "total_tokens": 15, "cost_usd": 0.01})  # fmt: skip
    session = {"mode": "agent", "model_usage": {
        "claude-sonnet-5-5": {"input_tokens": 1000, "output_tokens": 100, "cost_usd": 0.2},
        "claude-haiku-5-5": {"input_tokens": 50, "output_tokens": 5, "cost_usd": 0.001},
    }}  # fmt: skip
    usage = model_usage(session)
    assert usage["manager_session"]["claude-sonnet-5-5"]["total_tokens"] == 1100
    assert usage["model_calls"]["claude-haiku-5-5"]["calls"] == 1
    assert usage["by_model"]["claude-haiku-5-5"]["total_tokens"] == 70
    assert usage["cost_usd"] == pytest.approx(0.211)
    planner = model_usage({"mode": "planner", "model_usage": {"claude-haiku-5-5": {"cost_usd": 0.01}}})
    assert planner["manager_session"] == {} and planner["cost_usd"] == pytest.approx(0.01)


def test_egress_events_point_at_the_lines_of_this_run(tmp_path):
    log_path = tmp_path / "egress.jsonl"
    log_path.write_text('{"call": "earlier run"}\n')
    with egress.session(log_path=log_path):
        ra = audit.RunAudit.open(tmp_path / "run", "r1", via="chain", target=None, plugin=None)
        structured_call(system="s", user="u", tool=TOOL, validate=_need, model="claude-haiku-5-5",
                        client=Client([{"ok": True}]))  # fmt: skip
        ra.close("completed", 0)
    lines = _lines(ra.log.path)
    (eg,) = [x for x in lines if x["event"] == "egress"]
    sent = json.loads(log_path.read_text().splitlines()[1])
    assert eg["ref"] == "../egress.jsonl#L2" and eg["sha256"] == sent["sha256"] and eg["bytes"] == sent["bytes"]
    (cost,) = [x for x in lines if x["event"] == "cost"]
    assert cost["source"] == "model_call" and cost["model"] == "claude-haiku-5-5" and cost["call"] == "grade"
    assert lines[-1]["event"] == "end" and audit.ACTIVE is None


# ------------------------------------------------------------------ ecvt run


def _target(tmp_path: Path, extra: str = "") -> Path:
    target = tmp_path / "target"
    target.mkdir()
    (target / "openapi.json").write_text("{}")
    (target / "ecvt.yaml").write_text("version: 1\nproject: p\nsources:\n  - id: api\n    type: target\n"
                                      f"    base_url: {BASE}\n    environment: dev\n{extra}")  # fmt: skip
    return target


def _scenarios(tmp_path: Path) -> Path:
    from ecvt.schema import Scenario

    sc = Scenario.model_validate({
        "id": "sc-1", "title": "t", "category": "happy", "rationale": "r",
        "action": {"name": "ping", "method": "GET", "path": "/ping"},
        "expectation": {"expected_status": [200], "expected_behavior": "pong"},
    })  # fmt: skip
    path = tmp_path / "scenarios.jsonl"
    path.write_text(sc.model_dump_json() + "\n")
    return path


def _run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target: Path, out: Path) -> int:
    from ecvt import cli, execution

    real = httpx.AsyncClient
    api = httpx.MockTransport(lambda r: httpx.Response(200, json={"pong": True}))
    monkeypatch.setattr(execution.httpx, "AsyncClient", lambda **kw: real(transport=api, **kw))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ECVT_TRIGGER", raising=False)
    return cli.main(["run", "--target", str(target), "--scenarios", str(_scenarios(tmp_path)),
                     "--base-url", BASE, "--out-dir", str(out), "--no-judge"])  # fmt: skip


def test_ecvt_run_writes_the_audit_and_run_json_model_usage(tmp_path, monkeypatch):
    target = _target(tmp_path)
    out = tmp_path / "out"
    assert _run(tmp_path, monkeypatch, target, out) == 0
    lines = _lines(out / "audit.jsonl")
    assert verify(out / "audit.jsonl").ok
    trigger = lines[0]
    assert trigger["event"] == "trigger" and trigger["by"] == "cli" and trigger["via"] == "chain"
    assert trigger["ecvt_yaml_sha256"] == hashlib.sha256((target / "ecvt.yaml").read_bytes()).hexdigest()
    sources = {x["id"]: x for x in lines if x["event"] == "source"}
    assert set(sources) == {"ecvt.yaml", "scenarios"}
    (decision,) = [x for x in lines if x["event"] == "decision"]
    assert decision["subject"] == "sc-1" and decision["label"] == "rule" and decision["evidence"] == "scores.jsonl#L1"
    outputs = {x["path"]: x["sha256"] for x in lines if x["event"] == "output"}
    assert {"scenarios.jsonl", "executions.jsonl", "scores.jsonl", "run.json"} <= set(outputs)
    for name, digest in outputs.items():
        assert hashlib.sha256((out / name).read_bytes()).hexdigest() == digest
    assert lines[-1]["event"] == "end" and lines[-1]["status"] == "completed" and lines[-1]["exit_code"] == 0
    meta = json.loads((out / "run.json").read_text())
    assert meta["run_id"] == trigger["run_id"] and meta["model_usage"]["cost_usd"] == 0
    # nothing of the scenario text is in the audit
    assert "pong" not in (out / "audit.jsonl").read_text()


def test_ecvt_audit_show_and_export_and_a_tampered_run_is_refused(tmp_path, monkeypatch, capsys):
    from ecvt.cli import main

    target = _target(tmp_path)
    out = tmp_path / "out"
    assert _run(tmp_path, monkeypatch, target, out) == 0
    capsys.readouterr()
    assert main(["audit", "show", str(out)]) == 0
    assert "chain intact" in capsys.readouterr().out
    csv_path = tmp_path / "audit.csv"
    assert main(["audit", "export", str(out), "--format", "csv", "-o", str(csv_path)]) == 0
    assert len(list(csv.DictReader(csv_path.open()))) == len(_lines(out / "audit.jsonl"))

    path = out / "audit.jsonl"
    path.write_text(path.read_text().replace('"label": "rule"', '"label": "human"'))
    assert main(["audit", "show", str(out)]) == 1
    assert main(["audit", "export", str(out)]) == 1
    assert "Refused" in capsys.readouterr().err


def test_ecvt_run_prunes_old_audit_files_by_retention(tmp_path, monkeypatch):
    target = _target(tmp_path, "audit:\n  retention_days: 7\n")
    out = tmp_path / "out"
    old = out / "runs" / "old"
    old.mkdir(parents=True)
    _log(old, 1)
    _aged(old / "audit.jsonl", 30)
    assert _run(tmp_path, monkeypatch, target, out) == 0
    assert not (old / "audit.jsonl").exists()
    prune = [x for x in _lines(out / "audit.jsonl") if x["event"] == "prune"]
    assert prune and prune[0]["removed"][0]["file"] == "runs/old/audit.jsonl"


def test_a_page_started_run_says_so(tmp_path, monkeypatch):
    target = _target(tmp_path)
    out = tmp_path / "out"
    monkeypatch.setitem(os.environ, "ECVT_TRIGGER", "page")
    from ecvt import cli, execution

    real = httpx.AsyncClient
    api = httpx.MockTransport(lambda r: httpx.Response(200, json={}))
    monkeypatch.setattr(execution.httpx, "AsyncClient", lambda **kw: real(transport=api, **kw))
    assert cli.main(["run", "--target", str(target), "--scenarios", str(_scenarios(tmp_path)),
                     "--base-url", BASE, "--out-dir", str(out), "--no-judge"]) == 0  # fmt: skip
    assert _lines(out / "audit.jsonl")[0]["by"] == "page"


def test_a_manager_run_writes_its_audit_beside_state_and_run_json(tmp_path, monkeypatch):
    """--manager: the audit lives in runs/<run_id>/; stage model calls are cost events and
    run.json's model_usage counts them (the planner's own call is not counted twice)."""
    from agents.a01_manager import planner
    from agents.a01_manager.agent import StateStore
    from ecvt import cli

    def fake_planned(request: str, *, run_id: str, runs_dir: Path, **_: Any) -> dict[str, Any]:
        audit.LEDGER.add("plan_run", "claude-haiku-5-5", 1, {"input_tokens": 10, "output_tokens": 2,
                                                              "total_tokens": 12, "cost_usd": 0.001})  # fmt: skip
        audit.LEDGER.add("domain_model", "claude-haiku-5-5", 1, {"input_tokens": 90, "output_tokens": 8,
                                                                  "total_tokens": 98, "cost_usd": 0.009})  # fmt: skip
        store = StateStore(runs_dir)
        state = store.create(run_id, request, "cli")
        state["intent"] = {"name": "domain_analysis", "slots": {"target_system": "t"}}
        state["plan"] = ["domain_intel"]
        state["stages"]["domain_intel"].update(status="succeeded", usage={"cost_usd": 0.009})
        state["status"] = "completed"
        state["manager_session"] = {"mode": "planner", "total_cost_usd": 0.001,
                                    "model_usage": {"claude-haiku-5-5": {"cost_usd": 0.001}}}  # fmt: skip
        store.save(state)
        return state

    monkeypatch.setattr(planner, "run_planned", fake_planned)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ECVT_TRIGGER", raising=False)
    target = _target(tmp_path)
    out = tmp_path / "out"
    assert cli.main(["run", "--manager", "--target", str(target), "--base-url", BASE, "--out-dir", str(out)]) == 0
    (run_dir,) = (out / "runs").iterdir()
    lines = _lines(run_dir / "audit.jsonl")
    assert verify(run_dir / "audit.jsonl").ok
    assert lines[0]["via"] == "manager:planner" and lines[0]["run_id"] == run_dir.name
    assert {x["id"] for x in lines if x["event"] == "source"} == {"ecvt.yaml", "spec"}
    assert [x["call"] for x in lines if x["event"] == "cost"] == ["plan_run", "domain_model"]
    assert {"state.json", "run.json"} <= {x["path"] for x in lines if x["event"] == "output"}
    assert lines[-1]["event"] == "end" and lines[-1]["status"] == "completed"
    meta = json.loads((run_dir / "run.json").read_text())
    assert meta["model_usage"]["cost_usd"] == pytest.approx(0.01)
    assert meta["model_usage"]["by_model"]["claude-haiku-5-5"]["calls"] == 2
    assert lines[-1]["cost_usd"] == pytest.approx(0.01)
