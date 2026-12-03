"""a07 Regression (M5-T6): replay one frozen set on two versions, diff per scenario,
set the observation against the impact prediction, and the whole `ecvt impact` flow.

The replays here are real — the wallet app before and after c2, in process — scored
by the rules (no judge, no model)."""

import asyncio
import importlib.util
import json
import shutil
import uuid
from pathlib import Path

import httpx
import pytest

from agents.a06_evaluation.agent import score_scenarios
from agents.a07_regression.agent import (
    EXPLAIN_TOOL,
    Observation,
    _classify,
    _neutral,
    diff_runs,
    explain,
)
from ecvt.cli import main
from ecvt.eval_server import build_server
from ecvt.execution import RunnerConfig, run_scenarios
from ecvt.results import write_executions_jsonl
from ecvt.schema import read_scenarios_jsonl
from ecvt.scoring import write_scores_jsonl
from tests.test_scenario_generator import FakeClient, FakeToolUse

ROOT = Path(__file__).resolve().parents[1]
WALLET = ROOT / "examples" / "wallet-api"
C2 = WALLET / "changes" / "c2-history-endpoint"
FROZEN = WALLET / "scenarios" / "frozen-v1.jsonl"


def _replay(app_file: Path, out: Path) -> Path:
    spec = importlib.util.spec_from_file_location(f"wallet_{uuid.uuid4().hex}", app_file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    scenarios = read_scenarios_jsonl(FROZEN)

    async def go():
        transport = httpx.ASGITransport(app=module.app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await run_scenarios(scenarios, RunnerConfig(base_url="http://test"), client=client)

    records = asyncio.run(go())
    scores, _ = score_scenarios(scenarios, records, use_judge=False, server=build_server())
    out.mkdir(parents=True, exist_ok=True)
    write_executions_jsonl(out / "executions.jsonl", records)
    write_scores_jsonl(out / "scores.jsonl", scores)
    shutil.copyfile(FROZEN, out / "scenarios.jsonl")
    return out


@pytest.fixture(scope="module")
def runs(tmp_path_factory, monkeypatch_module):
    base = tmp_path_factory.mktemp("replays")
    return {
        "before": _replay(WALLET / "app.py", base / "before"),
        "again": _replay(WALLET / "app.py", base / "again"),
        "c2": _replay(C2 / "app.py", base / "c2"),
    }


@pytest.fixture(scope="module")
def monkeypatch_module():
    mp = pytest.MonkeyPatch()
    mp.delenv("WALLET_CONFIG", raising=False)
    yield mp
    mp.undo()


def _impact(tmp_path: Path, change: Path = C2) -> Path:
    out = tmp_path / "impact.json"
    assert main(["impact", "--change", str(change), "--scenarios", str(FROZEN), "--no-model", "-o", str(out)]) == 0
    return out


# ------------------------------------------------------------------ the diff


def test_the_same_version_twice_changes_nothing(runs):
    report = diff_runs(runs["before"], runs["again"])
    assert report.counts == {"unchanged": 28} and not report.alarm


def test_c2_observed_against_predicted(runs, tmp_path, monkeypatch):
    monkeypatch.chdir(ROOT)
    impact = json.loads(_impact(tmp_path).read_text())
    report = diff_runs(runs["before"], runs["c2"], impact=impact)
    assert report.change == "c2-history-endpoint" and report.alarm
    assert report.agreement == {"invalidated": {"changed": 5, "unchanged": 0},
                                "untouched": {"changed": 0, "unchanged": 23}}  # fmt: skip
    assert report.ids("newly_failing") == ["fz-28"]
    fz02 = next(s for s in report.scenarios if s.id == "fz-02")
    assert [p["status"] for p in fz02.before.probes] == [200] and [p["status"] for p in fz02.after.probes] == [404]
    assert fz02.title.startswith("Newly created account")


def test_run_ids_are_neutralised():
    body = {"account_id": "a-123", "items": [{"from": "a-123", "to": "b-9"}], "balance": 70}
    assert _neutral(body, {"src": "a-123", "dst": "b-9"}) == {
        "account_id": "{src}", "items": [{"from": "{src}", "to": "{dst}"}], "balance": 70}  # fmt: skip


@pytest.mark.parametrize(("before", "after", "change"), [
    ("pass", "fail", "newly_failing"), ("fail", "pass", "newly_passing"),
    ("pass", "inconclusive", "verdict_changed"), ("pass", "pass", "unchanged"),
])  # fmt: skip
def test_classes(before, after, change):
    assert _classify(Observation(verdict=before, action_statuses=[200]),
                     Observation(verdict=after, action_statuses=[200])) == change  # fmt: skip


def test_observation_only_and_one_sided():
    a = Observation(verdict="pass", action_statuses=[200], probes=[{"name": "b", "status": 200, "body": 70}])
    b = a.model_copy(update={"probes": [{"name": "b", "status": 200, "body": 69.55}]})
    assert _classify(a, b) == "observation_changed"
    assert _classify(a, None) == "only_before" and _classify(None, a) == "only_after"


# ------------------------------------------------------------------ the model step (faked)


def _why(ids, summary="The history endpoint moved.") -> FakeToolUse:
    return FakeToolUse(name=EXPLAIN_TOOL, input={"summary": summary,
                                                  "scenarios": [{"id": i, "why": f"{i} moved"} for i in ids]})  # fmt: skip


def test_explain_fills_why_for_changed_scenarios_only(runs):
    report = diff_runs(runs["before"], runs["c2"])
    changed = ["fz-02", "fz-13", "fz-16", "fz-22", "fz-28"]
    client = FakeClient([_why(changed[:-1]), _why(changed)])
    out = explain(report, document="History moves to GET /transactions.", client=client)
    assert out.summary == "The history endpoint moved." and out.usage["calls"] == 2
    assert {s.id: s.why for s in out.scenarios if s.why} == {i: f"{i} moved" for i in changed}
    prompt = client.messages.calls[0]["messages"][0]["content"]
    assert "History moves" in prompt and "fz-01" not in prompt
    assert "exactly once" in str(client.messages.calls[1]["messages"][-1]["content"])


def test_explain_makes_no_call_when_nothing_changed(runs):
    out = explain(diff_runs(runs["before"], runs["again"]), document="d", client=FakeClient([]))
    assert out.usage is None and out.summary.startswith("No scenario changed")


# ------------------------------------------------------------------ CLI


def test_cli_regression(runs, tmp_path, capsys):
    out = tmp_path / "r.json"
    assert main(["regression", "--before", str(runs["before"]), "--after", str(runs["c2"]), "-o", str(out)]) == 0
    assert "ALARM" in capsys.readouterr().out
    args = ["regression", "--before", str(runs["before"]), "--after", str(runs["c2"]), "-o", str(out)]
    assert main([*args, "--fail-on-alarm"]) == 2
    assert main([*args, "--explain"]) == 1  # the document is needed to explain


def test_cli_whole_flow(runs, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(ROOT)
    served = {"http://before": runs["before"], "http://after": runs["c2"]}
    replays = []

    def fake_replay(args, scenarios, base_url, out_dir):
        replays.append((Path(scenarios).name, base_url, out_dir.name))
        shutil.copytree(served[base_url], out_dir)

    monkeypatch.setattr("ecvt.cli._replay", fake_replay)
    flow = tmp_path / "flow"
    argv = ["impact", "--change", str(C2), "--scenarios", str(FROZEN), "--no-model",
            "--before-url", "http://before", "--after-url", "http://after", "--flow-dir", str(flow)]  # fmt: skip
    assert main(argv) == 0
    out = capsys.readouterr().out
    assert "route: generate_delta (rules)" in out and "ALARM" in out
    assert replays == [("frozen-v1.jsonl", "http://before", "before"), ("frozen-v1.jsonl", "http://after", "after")]
    for name in ("change.json", "impact.json", "route.json", "regression.json"):
        assert (flow / name).exists(), name
    regression = json.loads((flow / "regression.json").read_text())
    assert regression["agreement"]["invalidated"] == {"changed": 5, "unchanged": 0}


def test_cli_flow_needs_both_urls(tmp_path, monkeypatch):
    monkeypatch.chdir(ROOT)
    argv = ["impact", "--change", str(C2), "--scenarios", str(FROZEN), "--no-model", "--before-url", "http://x",
            "-o", str(tmp_path / "i.json")]  # fmt: skip
    assert main(argv) == 1


# ------------------------------------------------------------------ eval set (M5, a07 done)


def test_eval_dataset_runs_its_free_cases_offline():
    from ecvt.evals import load_dataset, run_dataset

    path = Path("agents/a07_regression/eval_dataset.jsonl")
    cases, _ = load_dataset(path)
    assert len(cases) >= 10
    report = run_dataset(path, skip_judge=True)
    assert report.results and all(r.passed for r in report.results), [
        r.detail for r in report.results
    ]
    assert {s for s, _ in report.skipped} == {c.id for c in cases if c.scoring == "llm-judge"}


def test_eval_adapter_explains_without_passing_the_expectations():
    from ecvt.evals import AdapterContext, EvalCase, adapt_regression

    case = EvalCase(id="x", category="edge", scoring="llm-judge", input={
        "document": "A fee is charged.", "expected": {"classes": {"fz-01": "secret-label"}},
        "before": {"fz-01": {"verdict": "pass", "action_statuses": [200], "probes": []}},
        "after": {"fz-01": {"verdict": "fail", "action_statuses": [200], "probes": []}}})  # fmt: skip
    client = FakeClient([_why(["fz-01"], "fee")])
    inv = adapt_regression(case, AdapterContext(client=client))
    assert inv.obj["summary"] == "fee" and inv.usage.calls == 1
    sent = json.dumps(client.messages.calls[0]["messages"])
    assert "secret-label" not in sent and "expected" not in sent
