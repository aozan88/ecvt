"""The change router (M5-T4a, ADR 0043): the rules, the open-case check that decides
whether a person is asked (capped by router.max_usd), and the paired benchmark."""

import importlib.util
import json
from pathlib import Path

import pytest

from agents.a01_manager.change_router import (
    OPEN_TOOL,
    render_check_input,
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


# ------------------------------------------------------------------ open-case check (faked)

SCENARIOS = read_scenarios_jsonl(FROZEN)


def _verdicts(ids, open_=(), quote="The document."):
    return FakeToolUse(name=OPEN_TOOL, input={"scenarios": [
        {"id": i, "verdict": "open" if i in open_ else "decided", "reason": "r",
         "case": "a self-transfer" if i in open_ else "", "quote": quote if i in open_ else ""} for i in ids]})  # fmt: skip


def _check(record, impact, client, **kw):
    return route_change(record, impact, router="rules+check", scenarios=SCENARIOS, client=client, **kw)


def test_the_check_asks_a_person_only_for_a_quoted_open_case():
    record, impact = _walk("c2-history-endpoint")
    ids, _ = render_check_input(record, impact, {s.id: s for s in SCENARIOS})
    client = FakeClient([_verdicts(ids, open_=[ids[0]], quote=record.document.split(".")[0])])
    d = _check(record, impact, client)
    assert (d.router, d.route, d.check) == ("rules+check", "ask_human", "asked")
    assert d.open_cases[0]["id"] == ids[0] and ids[0] in d.question and ids[0] in d.ambiguous
    assert d.usage["calls"] == 1 and d.delta_focus == []
    prompt = client.messages.calls[0]["messages"][0]["content"]
    assert "truth" not in prompt.lower() and "<change_document" in prompt


def test_ambiguous_scenarios_the_check_finds_settled_route_by_code():
    """M7-T0: the impact's `ambiguous` sent c1, c6, c7 and c8 to a person in 2–4 of 10
    runs. Now the check decides; settled, the route is the rules' own."""
    record, _ = _walk("c4-daily-limit")
    impact = _impact(("fz-01", "invalidated"), ("fz-04", "ambiguous"))
    client = FakeClient([_verdicts(["fz-01", "fz-04"])])
    d = _check(record, impact, client)
    assert d.route == "generate_delta" and "settled by the document" in d.reason
    assert route_by_rules(record, impact).route == "ask_human"  # the rules alone would ask


def test_an_open_case_needs_a_verbatim_quote():
    record, impact = _walk("c2-history-endpoint")
    ids, _ = render_check_input(record, impact, {s.id: s for s in SCENARIOS})
    client = FakeClient([_verdicts(ids, open_=[ids[0]], quote="words nobody wrote"), _verdicts(ids)])
    d = _check(record, impact, client)
    assert d.route == "generate_delta" and d.usage["calls"] == 2
    assert "not in the change, verbatim" in str(client.messages.calls[1]["messages"][-1]["content"])


def test_a_paraphrased_quote_is_sent_back_with_the_closest_passage():
    """M7-B: the check paraphrased the document in 7 of 80 routes and failed three times
    each, told only "not verbatim". A diff marker before the words is not a paraphrase."""
    record, impact = _walk("c2-history-endpoint")
    ids, _ = render_check_input(record, impact, {s.id: s for s in SCENARIOS})
    first = record.document.split(".")[0]
    reworded = " ".join(reversed(first.split()))
    client = FakeClient([_verdicts(ids, open_=[ids[0]], quote=reworded),
                         _verdicts(ids, open_=[ids[0]], quote="+ " + first)])  # fmt: skip
    d = _check(record, impact, client)
    assert d.check == "asked" and d.route == "ask_human" and d.usage["calls"] == 2
    assert "closest: " in str(client.messages.calls[1]["messages"][-1]["content"])


def test_the_check_is_skipped_above_its_cap_and_the_rules_decide():
    record, impact = _walk("c2-history-endpoint")
    client = FakeClient([])
    d = _check(record, impact, client, max_usd=0.00001)
    assert d.route == route_by_rules(record, impact).route and d.check.startswith("skipped: estimate $")
    assert client.messages.calls == [] and d.usage is None


def test_a_failed_check_leaves_the_rules_answer():
    record, _ = _walk("c4-daily-limit")
    impact = _impact(("fz-04", "ambiguous"))
    bad = FakeToolUse(name=OPEN_TOOL, input={"scenarios": []})
    d = _check(record, impact, FakeClient([bad] * 3))
    assert d.route == "ask_human" and d.check.startswith("failed: ") and d.usage["calls"] == 3


def test_no_check_where_code_needs_no_reading():
    record, impact = _walk("c3-transfer-fee")  # walk only: nothing links the setting
    client = FakeClient([])
    d = _check(record, impact, client)
    assert d.route == "ask_human" and d.check == "not needed" and client.messages.calls == []
    with pytest.raises(ValueError, match="pass scenarios"):
        route_change(record, impact, router="rules+check")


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
             for r, route in (("rules", "rerun_only"), ("rules+check", want))]]  # fmt: skip
    summary = bench.summarize(rows, ["rules", "rules+check"])
    assert summary["check_wins"] is True and summary["impact_cost_usd"] == 0.2


def test_a_failed_ingestion_is_left_out_of_that_run_not_the_benchmark(tmp_path, capsys, monkeypatch):
    """M7-B: one `StructuredCallError` from ingestion stopped `--runs 10` at run 3 with no
    summary. Now that change leaves that run for every router, and the summary says so."""
    from ecvt.llm import StructuredCallError, Usage

    bench = _bench()
    real = bench.ingest_change

    def ingest(folder, **kw):
        if folder.name.startswith("c3"):
            raise StructuredCallError("state_rule_changes produced no valid output in 3 attempts",
                                      ["attempt 3: a quote"], Usage(model="m"))  # fmt: skip
        return real(folder, **kw)

    monkeypatch.setattr(bench, "ingest_change", ingest)
    monkeypatch.setattr(bench, "FAILED", [])
    assert bench.main(["--runs", "1", "--no-model", "--label", "f", "--out-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "c3-transfer-fee: ingestion failed" in out and "ingestion failed 1x" in out
    summary = json.loads((tmp_path / "f" / "summary.json").read_text())
    assert summary["routers"]["rules"]["of"] == 4
    assert summary["ingestion_failed"][0]["error"].endswith("last error: attempt 3: a quote")


def test_the_check_must_also_beat_always_generate_delta():
    """M7-T0 (Project 01): no labelled change expects rerun_only, so a router that always
    says generate_delta scores 7 of 8. rules+check has to beat it as well as the rules,
    and per-class accuracy shows whether the one ask_human (c3) was found."""
    bench = _bench()
    rows = [[{"change": c, "router": r, "route": route, "expected": want, "correct": route == want,
              "impact_cost_usd": 0.0, "router_cost_usd": 0.0}
             for c, want in (("c1", "generate_delta"), ("c3", "ask_human"))
             for r, route in (("rules", "ask_human"), ("rules+check", "generate_delta"))]]  # fmt: skip
    summary = bench.summarize(rows, ["rules", "rules+check"])
    constant = summary["routers"]["always_generate_delta"]
    assert constant["mean"] == 1 and summary["routers"]["rules+check"]["mean"] == 1
    assert summary["check_wins"] is False
    assert summary["routers"]["rules+check"]["by_expected"] == {"ask_human": [0, 1], "generate_delta": [1, 1]}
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
