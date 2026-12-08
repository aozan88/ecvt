"""a03 delta mode (M5-T5): new edge cases for what a change touched — the focus is
enforced by code, the existing coverage is shown, nothing from the answers is."""

from pathlib import Path

import pytest

from agents.a01_manager.change_router import route_by_rules
from agents.a03_scenario_generator import delta as dm
from agents.a03_scenario_generator.agent import TOOL_NAME, load_system_prompt
from ecvt import llm
from ecvt.adapters import build_graph
from ecvt.changes import ingest_change
from ecvt.cli import main
from ecvt.impact import ImpactRecord, map_impact
from ecvt.schema import read_scenarios_jsonl
from tests.test_scenario_generator import FakeClient, FakeToolUse
from tests.test_schema import make_scenario

ROOT = Path(__file__).resolve().parents[1]
WALLET = ROOT / "examples" / "wallet-api"
CHANGES = WALLET / "changes"
FROZEN = WALLET / "scenarios" / "frozen-v1.jsonl"
EXISTING = read_scenarios_jsonl(FROZEN)


def _walk(change: str):
    record = ingest_change(CHANGES / change)
    graph = build_graph("w", spec=WALLET / "openapi.json", config=WALLET / "config.yaml", scenarios=FROZEN)
    impact = map_impact(record, graph, EXISTING, use_model=False)
    return record, impact, route_by_rules(record, impact)


def _keyed(sid: str, key: str = "k1") -> dict:
    s = make_scenario(sid, "adversarial", repeat=2)
    s["action"]["body"] = {**s["action"]["body"], "idempotency_key": key}
    return s


def _history(sid: str) -> dict:
    s = make_scenario(sid, "edge")
    s["action"] = {"name": "history", "method": "GET", "path": "/transactions", "query": {"account_id": "{src_id}"}}
    s["expectation"] = {"expected_status": [200], "expected_behavior": "Lists the account's transfers."}
    return s


def _payload(*scenarios: dict) -> FakeToolUse:
    return FakeToolUse(name=TOOL_NAME, input={"scenarios": list(scenarios)})


def _delta(change: str, client, count: int = 2, impact: ImpactRecord | None = None, focus=None):
    record, walk, route = _walk(change)
    spec = CHANGES / change / "openapi.json"
    return dm.generate_delta(
        spec_path=spec if spec.exists() else WALLET / "openapi.json", target="examples/wallet-api",
        record=record, impact=impact or walk, existing=EXISTING, focus=focus or route.delta_focus,
        count=count, client=client,
    )  # fmt: skip


# ------------------------------------------------------------------ c1: a new field


def test_c1_delta_targets_the_new_field():
    client = FakeClient([_payload(_keyed("a"), _keyed("b", "k2"))])
    delta, result = _delta("c1-idempotency-key", client)
    assert [s.id for s in delta.scenarios] == ["c1-idempotency-key-n01", "c1-idempotency-key-n02"]
    assert delta.delta_of == "c1-idempotency-key" and result.attempts == 1
    assert all("TransferIn.idempotency_key" in s.traces.fields for s in delta.scenarios)
    call = client.messages.calls[0]
    assert call["system"][0]["text"] == load_system_prompt()  # same cached prefix as a full run
    prompt = call["messages"][0]["content"]
    assert "idempotency_key" in prompt.split("<api_surface>")[1].split("</api_surface>")[0]
    assert "attribute:TransferIn.idempotency_key" in prompt.split("<focus>")[1]
    assert "Write exactly 2 new scenarios" in prompt and "truth" not in prompt.lower()


def test_off_focus_scenarios_are_sent_back():
    client = FakeClient([_payload(_keyed("a"), make_scenario("b")), _payload(_keyed("a"), _keyed("b"))])
    _set, result = _delta("c1-idempotency-key", client)
    assert result.attempts == 2
    correction = str(client.messages.calls[1]["messages"][-1]["content"])
    assert "b touch(es) nothing in the focus" in correction and "TransferIn.idempotency_key" in correction


def test_the_count_is_enforced():
    client = FakeClient([_payload(_keyed("a")), _payload(_keyed("a"), _keyed("b"))])
    assert _delta("c1-idempotency-key", client)[1].attempts == 2
    assert "write exactly 2 scenarios, not 1" in str(client.messages.calls[1]["messages"][-1]["content"])


# ------------------------------------------------------------------ c2: a moved operation


def test_c2_prompt_lists_what_to_replace_and_accepts_the_new_path():
    client = FakeClient([_payload(_history("a"), _history("b"))])
    delta, _ = _delta("c2-history-endpoint", client)
    assert all("GET /transactions" in s.traces.endpoints for s in delta.scenarios if "-n" in s.id)
    coverage = client.messages.calls[0]["messages"][0]["content"].split("<existing_coverage>")[1]
    replaced = coverage.split("No longer valid")[1]
    assert all(f"- {i} " in replaced for i in ("fz-02", "fz-13", "fz-16", "fz-22", "fz-28"))


def test_c2_a_removed_operation_is_not_offered_as_callable():
    """M7-T0 (c2 failed 9/10): the focus holds the removed operation, the prompt and the
    correction told the model to call it, and the trace check (against the contract
    after the change) rejected every call to it — an instruction it could not satisfy."""
    old = _history("a")
    old["action"] = {"name": "history", "method": "GET", "path": "/accounts/{src_id}/transactions"}
    client = FakeClient([_payload(old, _history("b")), _payload(_history("a"), _history("b"))])
    _d, result = _delta("c2-history-endpoint", client)
    assert result.attempts == 2
    removed = "GET /accounts/{account_id}/transactions"
    prompt = client.messages.calls[0]["messages"][0]["content"]
    offered = prompt.split("(one of: ")[1].split(")")[0]
    assert removed not in offered and "GET /transactions" in offered
    assert f"operation:{removed} (removed" in prompt.split("<focus>")[1]  # still shown as what changed
    correction = str(client.messages.calls[1]["messages"][-1]["content"])
    assert "a touch(es) nothing in the focus" in correction
    assert removed not in correction.split("one of:")[1]


def test_c2_a_removed_operation_gets_a_code_written_not_served_case():
    """M7-T0b (Project 03): since #117 the model cannot call a removed operation, so the
    labelled case "the removed path is no longer served" (c2-n4) could not be written.
    Code adds it, outside the model's count, from an invalidated scenario's own request."""
    client = FakeClient([_payload(_history("a"), _history("b"))])
    delta, _ = _delta("c2-history-endpoint", client)
    assert [s.id for s in delta.scenarios] == [
        "c2-history-endpoint-n01", "c2-history-endpoint-n02", "c2-history-endpoint-r01"]
    gone = delta.scenarios[-1]
    assert (gone.action.method.value, gone.category.value) == ("GET", "negative")
    assert gone.action.path.startswith("/accounts/{") and gone.action.path.endswith("}/transactions")
    assert sorted(gone.expectation.expected_status) == [404, 405, 410]
    assert gone.setup and not gone.expectation.probes  # the source's setup binds the path
    assert gone.traces.endpoints == ["GET /accounts/{account_id}/transactions"]


def test_no_removed_operation_adds_nothing():
    client = FakeClient([_payload(_keyed("a"), _keyed("b", "k2"))])
    delta, _ = _delta("c1-idempotency-key", client)
    assert [s.id[-3:] for s in delta.scenarios] == ["n01", "n02"]


# ------------------------------------------------------------------ settings


def test_an_unlinked_setting_is_not_checked_against_requests():
    client = FakeClient([_payload(make_scenario("a"), make_scenario("b"))])
    delta, _ = _delta("c4-daily-limit", client, focus=["config_key:daily_transfer_limit"])
    assert len(delta.scenarios) == 2
    focus = client.messages.calls[0]["messages"][0]["content"].split("<focus>")[1]
    assert "config_key:daily_transfer_limit (value: null -> 500)" in focus


def test_a_linked_setting_focuses_on_what_it_governs():
    _record, impact, _ = _walk("c3-transfer-fee")
    impact = impact.model_copy(update={"inferred_edges": [
        {"from": "config_key:transfer_fee_pct", "to": "operation:POST /transfers", "type": "governs",
         "confidence": "inferred", "quote": "q"}]})  # fmt: skip
    assert dm.focus_names(["config_key:transfer_fee_pct"], impact) == {"POST /transfers"}
    history = make_scenario("b")
    history["action"] = {"name": "read", "method": "GET", "path": "/accounts/{src_id}/balance"}
    client = FakeClient([_payload(make_scenario("a"), history), _payload(make_scenario("a"), make_scenario("b"))])
    _d, result = _delta("c3-transfer-fee", client, impact=impact, focus=["config_key:transfer_fee_pct"])
    assert result.attempts == 2
    prompt = client.messages.calls[0]["messages"][0]["content"]
    assert "acts on operation:POST /transfers" in prompt
    assert "- fz-01 [happy]" in prompt.split("do not repeat them:")[1]  # existing coverage on focus


def test_a_stored_column_focuses_on_the_requests_that_reach_it():
    """G6-1b (c6): a database column is on no request, so the operations and fields the
    walk crossed to reach it stand for it; a column that nothing reached adds nothing."""
    path = [
        {"from": "scenario:fz-01", "to": "operation:POST /transfers", "type": "exercises"},
        {"from": "operation:POST /transfers", "to": "attribute:TransferIn.amount", "type": "has_field"},
        {"from": "attribute:TransferIn.amount", "to": "attribute:db.transfers.amount", "type": "writes"},
    ]
    impact = ImpactRecord(change="c6", kind="business_rule", mode="rules-only", scenarios=[
        {"id": "fz-01", "label": "rerun", "reason": "r", "decided_by": "walk", "path": path}])  # fmt: skip
    focus = ["attribute:db.transfers.amount", "attribute:db.accounts.owner"]
    assert dm.focus_names(focus, impact) == {"POST /transfers", "TransferIn.amount"}
    assert dm.focus_names(["attribute:db.accounts.owner"], impact) == set()


@pytest.mark.parametrize(("count", "focus", "message"), [
    (0, ["attribute:TransferIn.idempotency_key"], "count"),
    (21, ["attribute:TransferIn.idempotency_key"], "count"),
    (2, [], "focus"),
])  # fmt: skip
def test_bad_arguments(count, focus, message):
    record, impact, _ = _walk("c1-idempotency-key")
    with pytest.raises(ValueError, match=message):
        dm.generate_delta(spec_path=WALLET / "openapi.json", target="t", record=record, impact=impact,
                          existing=EXISTING, focus=focus, count=count, client=FakeClient([]))  # fmt: skip


# ------------------------------------------------------------------ CLI


def _files(tmp_path, change):
    impact, route = tmp_path / "impact.json", tmp_path / "route.json"
    base = ["--change", f"examples/wallet-api/changes/{change}"]
    assert main(["impact", *base, "--scenarios", str(FROZEN), "--no-model", "-o", str(impact)]) == 0
    assert main(["route", *base, "--impact", str(impact), "-o", str(route)]) == 0
    return [*base, "--impact", str(impact), "--route", str(route), "--scenarios", str(FROZEN)]


def test_cli_delta(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(ROOT)
    fake = FakeClient([_payload(_keyed("a"), _keyed("b"))])
    real = llm.structured_call
    monkeypatch.setattr(dm, "structured_call", lambda **kw: real(**{**kw, "client": fake}))
    out = tmp_path / "delta.jsonl"
    assert main(["delta", *_files(tmp_path, "c1-idempotency-key"), "--count", "2", "-o", str(out)]) == 0
    assert "2 new scenarios for c1-idempotency-key" in capsys.readouterr().out
    assert [s.id for s in read_scenarios_jsonl(out)] == ["c1-idempotency-key-n01", "c1-idempotency-key-n02"]


def test_cli_delta_does_nothing_unless_routed_to_a_delta(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(ROOT)
    assert main(["delta", *_files(tmp_path, "c3-transfer-fee")]) == 0
    assert "route is ask_human; nothing to generate" in capsys.readouterr().out
