"""M8-T10: per-project run / day spend caps. Reached, the model is off for the rest of
the command and the walk goes on; nothing is sent once the cap is reached."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from ecvt import audit, budget
from ecvt.adapters import graph_before
from ecvt.changes import ingest_change
from ecvt.cli import _budget_meta, _manager_cap, budget_rules, main
from ecvt.impact import map_impact
from ecvt.llm import BudgetExceeded, StructuredCallError, structured_call
from ecvt.schema import read_scenarios_jsonl
from ecvt.sources import SourcesError, load

ROOT = Path(__file__).resolve().parents[1]
WALLET = ROOT / "examples" / "wallet-api"
FROZEN = WALLET / "scenarios" / "frozen-v1.jsonl"
C4 = WALLET / "changes" / "c4-daily-limit"  # a config change: the model links, then classifies
TOOL = {"name": "grade", "input_schema": {"type": "object", "properties": {}}}
HAIKU = "claude-haiku-5-5"


class Client:
    """Answers every call; counts how many were made."""

    def __init__(self) -> None:
        self.calls = 0
        self.messages = self

    def create(self, **kwargs: Any) -> Any:
        self.calls += 1
        block = SimpleNamespace(type="tool_use", name=kwargs["tools"][0]["name"], input={"ok": True}, id="t")
        usage = SimpleNamespace(input_tokens=100_000, output_tokens=10_000, cache_read_input_tokens=0,
                                cache_creation_input_tokens=0)  # fmt: skip
        return SimpleNamespace(content=[block], usage=usage, stop_reason="tool_use")


def _call(client: Client) -> Any:
    return structured_call(system="s", user="u", tool=TOOL, validate=lambda d: d, model=HAIKU, client=client)


@pytest.fixture(autouse=True)
def _fresh_ledger():
    audit.LEDGER.reset()
    yield
    audit.LEDGER.reset()


def test_a_zero_cap_sends_nothing():
    client = Client()
    with budget.session(run_max_usd=0.0), pytest.raises(BudgetExceeded, match="model off"):
        _call(client)
    assert client.calls == 0 and audit.LEDGER.total_usd() == 0


def test_the_run_cap_turns_the_model_off_after_the_call_that_reaches_it():
    client = Client()
    with budget.session(run_max_usd=0.01) as b:
        _call(client)  # under the cap when it starts
        cost = b.spent
        assert cost > 0.01  # this fake call alone passes it: the most a run can go over
        with pytest.raises(BudgetExceeded) as exc:
            _call(client)
        assert isinstance(exc.value, StructuredCallError)  # every caller already survives one
        assert client.calls == 1 and b.off and "run_max_usd $0.01" in b.off
        assert b.summary() == {"run_max_usd": 0.01, "day_max_usd": None, "spent_usd": cost,
                               "day_spent_usd": cost, "model_off": b.off}  # fmt: skip
    with budget.session(run_max_usd=None):  # a new command starts with the model on
        _call(client)
    assert client.calls == 2


def test_the_day_cap_counts_this_projects_spend_today_only(tmp_path):
    ledger = tmp_path / "budget-ledger.jsonl"
    yesterday = (datetime.now(UTC) - timedelta(days=1)).date().isoformat()
    ledger.write_text("".join(json.dumps(r) + "\n" for r in (
        {"date": budget.today(), "project": "shop", "usd": 0.6},
        {"date": budget.today(), "project": "other", "usd": 9.0},
        {"date": yesterday, "project": "shop", "usd": 9.0})))  # fmt: skip
    assert budget.day_spent(ledger, "shop") == 0.6
    client = Client()
    with budget.session(project="shop", day_max_usd=0.5, ledger=ledger), pytest.raises(BudgetExceeded,
                                                                                         match="shop spend today"):
        _call(client)
    assert client.calls == 0
    with budget.session(project="shop", day_max_usd=10.0, ledger=ledger) as b:
        _call(client)
    rows = [json.loads(line) for line in ledger.read_text().splitlines()]
    assert rows[-1] == {"date": budget.today(), "project": "shop", "usd": b.spent}  # amounts only, no text
    assert set(rows[-1]) == {"date", "project", "usd"}


def test_reaching_a_cap_is_an_audit_event(tmp_path):
    log = audit.activate(audit.AuditLog(tmp_path / "audit.jsonl", "run-x"))
    try:
        with budget.session(run_max_usd=0.0), pytest.raises(BudgetExceeded):
            _call(Client())
    finally:
        audit.activate(None)
    events = [json.loads(line) for line in log.path.read_text().splitlines()]
    assert [e["event"] for e in events] == ["budget"] and events[0]["run_max_usd"] == 0.0
    assert audit.verify(log.path).ok


def test_with_the_model_off_the_impact_walk_goes_on():
    record = ingest_change(C4, root=ROOT)
    scenarios = read_scenarios_jsonl(FROZEN)
    graph = graph_before(record, spec=WALLET / "openapi.json", scenarios=FROZEN, root=ROOT)
    client = Client()
    with budget.session(run_max_usd=0.0):
        impact = map_impact(record, graph, scenarios, change_file=C4 / "change.yaml", use_model=True, client=client)
    assert client.calls == 0
    assert "model off" in impact.model_error
    assert {s.decided_by for s in impact.scenarios} <= {"walk", "rule"}  # no model decision, every scenario labelled
    assert len(impact.scenarios) == len(scenarios)


def test_ecvt_impact_with_max_usd_zero_finishes_without_the_model(tmp_path, capsys):
    out = tmp_path / "impact.json"
    argv = ["impact", "--change", str(C4), "--scenarios", str(FROZEN), "--max-usd", "0", "-o", str(out)]
    assert main(argv) == 0
    data = json.loads(out.read_text())
    assert "model off" in data["model_error"]
    assert not (data.get("usage") or {}).get("cost_usd")  # nothing was sent
    assert "model off" in capsys.readouterr().err


def _project(tmp_path: Path, block: str) -> Path:
    (tmp_path / "ecvt.yaml").write_text("version: 1\nproject: shop\nsources:\n"
                                        "  - {id: api, type: repo, path: ., contract: openapi.json}\n" + block)  # fmt: skip
    return tmp_path


def test_ecvt_yaml_sets_the_caps_and_max_usd_only_lowers_them(tmp_path):
    target = _project(tmp_path, "budget: {run_max_usd: 0.5, day_max_usd: 5, ledger: spend/ledger.jsonl}\n")
    rules = budget_rules(SimpleNamespace(target=str(target), max_usd=None))
    assert rules == {"run_max_usd": 0.5, "day_max_usd": 5.0, "project": "shop",
                     "ledger": target / "spend" / "ledger.jsonl"}  # fmt: skip
    assert budget_rules(SimpleNamespace(target=str(target), max_usd=0.1))["run_max_usd"] == 0.1
    assert budget_rules(SimpleNamespace(target=str(target), max_usd=9.0))["run_max_usd"] == 0.5
    none = budget_rules(SimpleNamespace(target=str(tmp_path / "nowhere"), max_usd=None))
    assert none["run_max_usd"] is None and "day_max_usd" not in none
    (tmp_path / "neg").mkdir()
    with pytest.raises(SourcesError, match="run_max_usd"):
        load(_project(tmp_path / "neg", "budget: {run_max_usd: -1}\n") / "ecvt.yaml")


def test_run_json_and_the_manager_session_see_the_budget():
    assert _budget_meta() == {} and _manager_cap(2.0) == 2.0  # no cap: as before
    with budget.session(run_max_usd=0.3):
        assert _budget_meta()["budget"]["run_max_usd"] == 0.3
        assert _manager_cap(2.0) == 0.3  # the a01 SDK session gets only the room left
        assert _manager_cap(0.1) == 0.1
