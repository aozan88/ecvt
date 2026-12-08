"""The Manager's change router (M5-T4a): rules by default, the manager as a
challenger with the same output, and the paired benchmark that compares them."""

import importlib.util
import json
from pathlib import Path

import pytest

from agents.a01_manager.change_router import (
    ROUTE_TOOL,
    render_router_input,
    route_by_rules,
    route_change,
)
from ecvt.adapters import build_graph
from ecvt.changes import ChangeItem, ChangeRecord, ingest_change
from ecvt.cli import main
from ecvt.impact import ImpactRecord, ScenarioImpact, map_impact
from ecvt.schema import read_scenarios_jsonl
from tests.test_scenario_generator import FakeClient, FakeToolUse

ROOT = Path(__file__).resolve().parents[1]
WALLET = ROOT / "examples" / "wallet-api"
CHANGES = WALLET / "changes"
FROZEN = WALLET / "scenarios" / "frozen-v1.jsonl"


def _walk(change: str) -> tuple[ChangeRecord, ImpactRecord]:
    record = ingest_change(CHANGES / change)
    graph = build_graph("w", spec=WALLET / "openapi.json", config=WALLET / "config.yaml", scenarios=FROZEN)
    return record, map_impact(record, graph, read_scenarios_jsonl(FROZEN), use_model=False)


def _impact(*rows: tuple[str, str], unreached=()) -> ImpactRecord:
    return ImpactRecord(change="t", kind="api", mode="rules+model", unreached=list(unreached),
                        scenarios=[ScenarioImpact(id=i, label=lab, reason="r", decided_by="model",
                                                  elements=["operation:POST /transfers"])
                                   for i, lab in rows])  # fmt: skip


def _record(*items: ChangeItem, diffed=("contract",)) -> ChangeRecord:
    return ChangeRecord(id="t", kind="api", title="A change", document="The document.",
                        diffed=list(diffed), items=list(items))  # fmt: skip


def _item(element: str, change: str) -> ChangeItem:
    return ChangeItem(kind="api", element=element, change=change, pointer="/x")


# ------------------------------------------------------------------ rules


def test_rules_on_the_walk_only_benchmark():
    routes = {c: route_by_rules(*_walk(c)) for c in
              ("c1-idempotency-key", "c2-history-endpoint", "c3-transfer-fee", "c5-no-self-transfer")}  # fmt: skip
    c1, c2 = routes["c1-idempotency-key"], routes["c2-history-endpoint"]
    assert (c1.route, c1.delta_focus) == ("generate_delta", ["attribute:TransferIn.idempotency_key"])
    assert c1.invalidated == [] and len(c1.rerun) == 22
    assert c2.route == "generate_delta" and c2.invalidated == ["fz-02", "fz-13", "fz-16", "fz-22", "fz-28"]
    assert "operation:GET /accounts/{account_id}/transactions" in c2.delta_focus
    for c in ("c3-transfer-fee", "c5-no-self-transfer"):
        assert routes[c].route == "ask_human" and routes[c].question
        assert "nothing links" in routes[c].reason


def test_rules_ask_a_person_about_ambiguous_scenarios():
    d = route_by_rules(_record(_item("attribute:TransferIn.amount", "type")),
                       _impact(("fz-01", "invalidated"), ("fz-04", "ambiguous")))  # fmt: skip
    assert (d.route, d.ambiguous, d.invalidated) == ("ask_human", ["fz-04"], ["fz-01"])
    assert "fz-04" in d.question


def test_rules_rerun_when_nothing_behavioural_changed():
    d = route_by_rules(_record(_item("operation:POST /transfers", "unsupported")),
                       _impact(("fz-01", "rerun"), ("fz-02", "untouched")))  # fmt: skip
    assert (d.route, d.rerun, d.delta_focus) == ("rerun_only", ["fz-01"], [])


def test_rules_delta_focus_includes_what_invalidated_scenarios_depend_on():
    d = route_by_rules(_record(), _impact(("fz-01", "invalidated")))
    assert d.route == "generate_delta" and d.delta_focus == ["operation:POST /transfers"]


def test_a_business_rule_is_behavioural_once_linked():
    d = route_by_rules(_record(diffed=()), _impact(("fz-05", "rerun")))
    assert (d.route, d.delta_focus) == ("generate_delta", ["rule:t"])


# ------------------------------------------------------------------ manager (faked)


def _route(route: str, question: str = "", focus=()) -> FakeToolUse:
    return FakeToolUse(name=ROUTE_TOOL, input={"route": route, "reason": "because",
                                               "question": question, "delta_focus": list(focus)})  # fmt: skip


def test_manager_routes_and_code_fills_the_lists():
    record, impact = _walk("c4-daily-limit")
    client = FakeClient([_route("generate_delta", focus=["config_key:daily_transfer_limit"])])
    d = route_change(record, impact, router="manager", client=client)
    assert (d.router, d.route, d.delta_focus) == ("manager", "generate_delta", ["config_key:daily_transfer_limit"])
    assert d.usage["calls"] == 1 and d.model
    call = client.messages.calls[0]
    focus = call["tools"][0]["input_schema"]["properties"]["delta_focus"]["items"]
    assert focus["enum"] == ["config_key:daily_transfer_limit"]
    prompt = call["messages"][0]["content"]
    assert "daily_transfer_limit" in prompt and "Unreached changed elements" in prompt
    assert "truth" not in prompt.lower()


@pytest.mark.parametrize(("bad", "message"), [(_route("ask_human"), "question"),
                                              (_route("generate_delta"), "delta_focus")])  # fmt: skip
def test_manager_answers_are_checked(bad, message):
    record, impact = _walk("c3-transfer-fee")
    client = FakeClient([bad, _route("ask_human", question="Which operations charge the fee?")])
    d = route_change(record, impact, router="manager", client=client)
    assert d.route == "ask_human" and d.usage["calls"] == 2
    assert message in str(client.messages.calls[1]["messages"][-1]["content"])


def test_manager_cannot_focus_only_on_a_removed_element():
    """M7-T0 (Project 01): the focus enum offers c2's removed operation. Chosen alone it
    leaves a03 nothing callable (#117), and its focus check would pass silently."""
    from agents.a01_manager.change_router import load_router_prompt

    removed, added = "operation:GET /accounts/{account_id}/transactions", "operation:GET /transactions"
    record, impact = _walk("c2-history-endpoint")
    client = FakeClient([_route("generate_delta", focus=[removed]), _route("generate_delta", focus=[removed, added])])
    d = route_change(record, impact, router="manager", client=client)
    assert d.delta_focus == [removed, added] and d.usage["calls"] == 2
    correction = str(client.messages.calls[1]["messages"][-1]["content"])
    assert "removed" in correction and added in correction
    assert "a `removed` item in the typed diff is never callable" in " ".join(load_router_prompt().split())


def test_router_input_lists_reached_scenarios_only():
    record, impact = _walk("c2-history-endpoint")
    text = render_router_input(record, impact)
    assert text.count("invalidated (rule)") == 5 and "untouched" not in text.split("Impact")[1].split("\n", 1)[1]


def test_unknown_router():
    with pytest.raises(ValueError, match="unknown router"):
        route_change(*_walk("c2-history-endpoint"), router="vote")


# ------------------------------------------------------------------ CLI and benchmark


def test_cli_route(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(ROOT)
    change = "examples/wallet-api/changes/c2-history-endpoint"
    impact = tmp_path / "impact.json"
    assert main(["impact", "--change", change, "--scenarios", str(FROZEN), "--no-model", "-o", str(impact)]) == 0
    assert main(["route", "--change", change, "--impact", str(impact), "-o", str(tmp_path / "r.json")]) == 0
    assert "generate_delta" in capsys.readouterr().out
    other = "examples/wallet-api/changes/c1-idempotency-key"
    assert main(["route", "--change", other, "--impact", str(impact)]) == 1


def _bench():
    spec = importlib.util.spec_from_file_location("route_benchmark", ROOT / "scripts" / "route_benchmark.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(("truth", "route"), [
    ({"ambiguous": [1], "new": [1]}, "ask_human"), ({"invalidated": [1]}, "generate_delta"),
    ({"new": [1]}, "generate_delta"), ({"rerun": [1]}, "rerun_only"),
])  # fmt: skip
def test_expected_route(truth, route):
    assert _bench().expected_route(truth) == route


def test_benchmark_offline_run(tmp_path, capsys):
    bench = _bench()
    assert bench.main(["--runs", "1", "--no-model", "--label", "t", "--out-dir", str(tmp_path)]) == 0
    assert "rules: 3/5 median" in capsys.readouterr().out
    assert (tmp_path / "t" / "run-01" / "route-rules-c2-history-endpoint.json").exists()
    rows = [[{"change": c, "router": r, "route": route, "expected": want, "correct": route == want,
              "impact_cost_usd": 0.1, "router_cost_usd": 0.01}
             for c, want in (("c1", "generate_delta"), ("c3", "ask_human"))
             for r, route in (("rules", "rerun_only"), ("manager", want))]]  # fmt: skip
    summary = bench.summarize(rows, ["rules", "manager"])
    assert summary["manager_wins"] is True and summary["impact_cost_usd"] == 0.2


def test_the_manager_must_also_beat_always_generate_delta():
    """M7-T0 (Project 01): no labelled change expects rerun_only, so a router that always
    says generate_delta scores 7 of 8. The manager has to beat it as well as the rules,
    and per-class accuracy shows whether the one ask_human (c3) was found."""
    bench = _bench()
    rows = [[{"change": c, "router": r, "route": route, "expected": want, "correct": route == want,
              "impact_cost_usd": 0.0, "router_cost_usd": 0.0}
             for c, want in (("c1", "generate_delta"), ("c3", "ask_human"))
             for r, route in (("rules", "ask_human"), ("manager", "generate_delta"))]]  # fmt: skip
    summary = bench.summarize(rows, ["rules", "manager"])
    constant = summary["routers"]["always_generate_delta"]
    assert constant["mean"] == 1 and summary["routers"]["manager"]["mean"] == 1
    assert summary["manager_wins"] is False
    assert summary["routers"]["manager"]["by_expected"] == {"ask_human": [0, 1], "generate_delta": [1, 1]}
    assert summary["routers"]["rules"]["by_expected"] == {"ask_human": [1, 1], "generate_delta": [0, 1]}


def test_benchmark_offline_run_on_set_v2(tmp_path, capsys):
    """M6-T3: the three new kinds route offline; the decision and integration
    documents are read by code into sections (ADR 0039): the walk reaches
    scenarios from them, and the rule router asks for new cases, as their truth does."""
    bench = _bench()
    assert bench.main(["--runs", "1", "--no-model", "--set", "v2", "--label", "t", "--out-dir", str(tmp_path)]) == 0
    routes = {p.name: json.loads(p.read_text())["route"] for p in (tmp_path / "t" / "run-01").glob("route-*.json")}
    assert routes["route-rules-c6-owner-and-balance-constraints.json"] == "generate_delta"
    assert routes["route-rules-c7-transfer-amount-bounds.json"] == "generate_delta"
    assert routes["route-rules-c8-history-from-ledger.json"] == "generate_delta"
    bench.SET = "v1"


def test_set_all_reports_v1_and_v2_apart(tmp_path, capsys):
    bench = _bench()
    assert bench.main(["--runs", "1", "--no-model", "--set", "all", "--label", "t", "--out-dir", str(tmp_path)]) == 0
    summary = json.loads((tmp_path / "t" / "summary.json").read_text())
    assert set(summary["by_set"]) == {"v1", "v2"}
    assert summary["by_set"]["v1"]["rules"]["of"] == 5 and summary["by_set"]["v2"]["rules"]["of"] == 3
    assert "this benchmark's 8 changes" in capsys.readouterr().out
    bench.SET = "v1"
