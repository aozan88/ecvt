"""The Canonical Domain Graph (ADR 0028) and its adapters (M5-T2b), and the
scenario traces computed from the same matching (M5-T2)."""

import json
from pathlib import Path

import pytest
import yaml

from ecvt.adapters import APIAdapter, build_graph
from ecvt.adapters.scenarios import compute_traces, with_traces
from ecvt.cli import main
from ecvt.graph import SCHEMA_VERSION, Evidence, Graph, GraphError, Source
from ecvt.schema import ScenarioSetDraft, read_scenarios_jsonl, write_scenarios_jsonl

ROOT = Path(__file__).resolve().parents[1]
WALLET = ROOT / "examples" / "wallet-api"
CHANGES = WALLET / "changes"
SPEC = WALLET / "openapi.json"
CONFIG = WALLET / "config.yaml"
FROZEN = WALLET / "scenarios" / "frozen-v1.jsonl"


def _wallet(spec: Path = SPEC, config: Path | None = CONFIG) -> Graph:
    return build_graph("wallet-api", spec=spec, config=config, scenarios=FROZEN, root=ROOT)


def _resolve(doc, ptr: str):
    for token in ptr.lstrip("/").split("/") if ptr else []:
        token = token.replace("~1", "/").replace("~0", "~")
        doc = doc[int(token)] if isinstance(doc, list) else doc[token]
    return doc


# ------------------------------------------------------------------ the wallet graph


def test_wallet_graph_nodes():
    g = _wallet()
    assert g.counts() == {"attribute": 13, "config_key": 2, "entity": 4, "operation": 4, "scenario": 28}
    for nid in (
        "operation:POST /transfers",
        "entity:TransferIn",
        "attribute:TransferIn.amount",
        "attribute:GET /accounts/{account_id}/balance#path.account_id",
        "config_key:transfer_fee_pct",
        "scenario:fz-11",
    ):
        assert nid in g.nodes, nid
    assert g.nodes["attribute:TransferIn.amount"].attrs["required"] is True
    assert g.nodes["config_key:daily_transfer_limit"].attrs["value"] is None
    assert "UTC day" in g.nodes["config_key:daily_transfer_limit"].attrs["comment"]
    assert [s.id for s in g.sources.values()] == ["openapi", "config", "scenarios"]
    assert g.sources["openapi"].path == "examples/wallet-api/openapi.json"


def test_contract_edges():
    g = _wallet()
    accepted = {e.target for e in g.edges_from("operation:POST /transfers") if e.type == "accepts"}
    assert accepted == {
        "entity:TransferIn",
        "attribute:TransferIn.amount",
        "attribute:TransferIn.from_account",
        "attribute:TransferIn.to_account",
    }
    has = {e.target for e in g.edges_from("entity:TransferIn")}
    assert has == accepted - {"entity:TransferIn"}
    assert not g.edges_from("config_key:transfer_fee_pct")  # no governs edges until M5-T4


def test_scenario_edges_point_at_the_steps():
    g = _wallet()
    edges = {(e.target, e.type): [ev.pointer for ev in e.evidence] for e in g.edges_from("scenario:fz-01")}
    assert edges[("operation:POST /transfers", "exercises")] == ["/0/action"]
    assert edges[("operation:POST /accounts", "exercises")] == ["/0/setup/0", "/0/setup/1"]
    assert edges[("attribute:TransferIn.amount", "exercises")] == ["/0/action/body/amount"]
    probe = ("operation:GET /accounts/{account_id}/balance", "observes")
    assert edges[probe] == ["/0/expectation/probes/0", "/0/expectation/probes/1"]


def test_every_edge_has_evidence_that_resolves():
    g = _wallet()
    docs = {
        "openapi": json.loads(SPEC.read_text()),
        "config": yaml.safe_load(CONFIG.read_text()),
        "scenarios": [json.loads(line) for line in FROZEN.read_text().splitlines()],
    }
    assert g.edges
    for edge in g.edges.values():
        assert edge.evidence and edge.confidence == "explicit"
        for ev in edge.evidence:
            _resolve(docs[ev.source], ev.pointer)  # raises if the pointer is wrong
    for node in g.nodes.values():
        _resolve(docs[node.attrs["source"]], node.attrs["pointer"])


def test_builds_are_byte_identical(tmp_path):
    a = _wallet().write(tmp_path / "a.json")
    b = _wallet().write(tmp_path / "b.json")
    assert a.read_bytes() == b.read_bytes()
    assert json.loads(a.read_text())["schema_version"] == SCHEMA_VERSION


def test_round_trip(tmp_path):
    g = _wallet()
    back = Graph.read(g.write(tmp_path / "g.json"))
    assert back.to_dict() == g.to_dict()


def test_dependents_walk_carries_its_path():
    g = _wallet()
    deps = g.dependents(["attribute:TransferIn.amount"])
    path = deps["scenario:fz-01"]
    assert [(e.source, e.type, e.target) for e in path] == [
        ("scenario:fz-01", "exercises", "attribute:TransferIn.amount")
    ]
    assert "entity:TransferIn" in deps and "operation:POST /transfers" in deps


# ------------------------------------------------------------------ the schema is enforced


def _tiny() -> Graph:
    g = Graph("t")
    g.add_source(Source("s", "openapi", "s.json", "0" * 64))
    g.add_node("operation", "GET /x")
    g.add_node("scenario", "sc-1")
    return g


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (("scenario:sc-1", "operation:GET /x", "invokes", [Evidence("s", "")]), "unknown edge type"),
        (("scenario:sc-1", "operation:GET /x", "exercises", []), "no evidence"),
        (("scenario:sc-1", "operation:GET /y", "exercises", [Evidence("s", "")]), "no node"),
        (("scenario:sc-1", "operation:GET /x", "exercises", [Evidence("doc", "")]), "unknown source"),
        (("operation:GET /x", "scenario:sc-1", "observes", [Evidence("s", "")]), "leave a scenario"),
    ],
)
def test_bad_edges_are_refused(args, message):
    with pytest.raises(GraphError, match=message):
        _tiny().add_edge(*args)


def test_unknown_node_type_and_confidence_are_refused():
    g = _tiny()
    with pytest.raises(GraphError, match="unknown node type"):
        g.add_node("table", "users")
    with pytest.raises(GraphError, match="unknown confidence"):
        g.add_edge("scenario:sc-1", "operation:GET /x", "exercises", Evidence("s", ""), "likely")


def test_same_edge_twice_merges_evidence_and_keeps_stronger_confidence():
    g = _tiny()
    g.add_edge("scenario:sc-1", "operation:GET /x", "exercises", Evidence("s", "/1"), "inferred")
    g.add_edge("scenario:sc-1", "operation:GET /x", "exercises", Evidence("s", "/0"), "explicit")
    (edge,) = g.edges.values()
    assert edge.confidence == "explicit"
    assert [ev.pointer for ev in edge.evidence] == ["/0", "/1"]


@pytest.mark.parametrize(("version", "ok"), [("1.0", True), ("1.7", True), ("2.0", False), ("", False)])
def test_reader_refuses_an_unknown_major(version, ok):
    data = {**_tiny().to_dict(), "schema_version": version}
    if ok:
        assert Graph.from_dict(data).target == "t"
    else:
        with pytest.raises(GraphError, match="not readable"):
            Graph.from_dict(data)


# ------------------------------------------------------------------ before and after a change


def test_c1_adds_one_attribute():
    before, after = _wallet(), _wallet(CHANGES / "c1-idempotency-key" / "openapi.json")
    assert set(after.nodes) - set(before.nodes) == {"attribute:TransferIn.idempotency_key"}
    assert set(before.nodes) <= set(after.nodes)


def test_c2_removed_operation_reaches_the_invalidated_scenarios():
    before, after = _wallet(), _wallet(CHANGES / "c2-history-endpoint" / "openapi.json")
    removed = set(before.nodes) - set(after.nodes)
    assert "operation:GET /accounts/{account_id}/transactions" in removed
    assert "operation:GET /transactions" in after.nodes
    reached = {n.split(":", 1)[1] for n in before.dependents(removed) if n.startswith("scenario:")}
    # Smoke check, not the impact mapper (M5-T4): for a removed path the walk alone
    # finds exactly the labelled answer.
    truth = yaml.safe_load((CHANGES / "c2-history-endpoint" / "truth.yaml").read_text())
    assert reached == {item["id"] for item in truth["invalidated"]}


def test_c3_changes_a_config_value_only():
    before = _wallet().to_dict()
    after = _wallet(config=CHANGES / "c3-transfer-fee" / "config.yaml").to_dict()
    changed = [(b["id"], b["attrs"].get("value"), a["attrs"].get("value"))
               for b, a in zip(before["nodes"], after["nodes"], strict=True) if a != b]  # fmt: skip
    assert changed == [("config_key:transfer_fee_pct", 0, 1.5)]


# ------------------------------------------------------------------ traces (M5-T2)


def test_traces_of_a_transfer_scenario():
    index = APIAdapter(SPEC).index()
    fz01 = read_scenarios_jsonl(FROZEN)[0]
    t = compute_traces(fz01, index)
    assert t.endpoints == ["GET /accounts/{account_id}/balance", "POST /accounts", "POST /transfers"]
    assert t.entities == ["AccountIn", "TransferIn"]
    assert "TransferIn.amount" in t.fields and "AccountIn.owner" in t.fields
    assert t.rules == t.workflows == t.integrations == []


def test_trace_names_are_graph_node_names():
    g, index = _wallet(), APIAdapter(SPEC).index()
    names = {n.name for n in g.nodes.values()}
    for scenario in read_scenarios_jsonl(FROZEN):
        t = compute_traces(scenario, index)
        assert set(t.endpoints + t.entities + t.fields) <= names, scenario.id


def test_traces_are_optional_and_never_on_the_wire(tmp_path):
    scenarios = read_scenarios_jsonl(FROZEN)
    assert all(s.traces is None for s in scenarios)
    assert "traces" not in json.dumps(ScenarioSetDraft.model_json_schema())
    traced = with_traces(scenarios, APIAdapter(SPEC).index())
    back = read_scenarios_jsonl(write_scenarios_jsonl(tmp_path / "s.jsonl", _set(traced)))
    assert [s.traces for s in back] == [s.traces for s in traced]


def test_index_prefers_literal_segments():
    index = APIAdapter(CHANGES / "c2-history-endpoint" / "openapi.json").index()
    assert index.match("GET", "/transactions?account_id=1").name == "GET /transactions"
    assert index.match("GET", "/accounts/{src}/balance").name == "GET /accounts/{account_id}/balance"
    assert index.match("GET", "/accounts/abc-1/balance/").name == "GET /accounts/{account_id}/balance"
    assert index.match("POST", "/accounts/x/balance") is None
    assert index.match("GET", "/admin") is None


def _set(scenarios):
    from ecvt.schema import ScenarioSet

    return ScenarioSet(target="wallet-api", spec_title="Wallet", scenarios=scenarios, model="none")


# ------------------------------------------------------------------ CLI


def test_cli_graph(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(ROOT)
    out = tmp_path / "graph.json"
    assert main(["graph", "--target", "examples/wallet-api", "--scenarios", str(FROZEN), "-o", str(out)]) == 0
    assert "scenario=28" in capsys.readouterr().out
    assert Graph.read(out).to_dict() == _wallet().to_dict()


def test_control_edges_are_walked_forward():
    # A setting governs an operation: scenarios on the operation depend on the setting.
    g = _wallet()
    g.add_edge("config_key:transfer_fee_pct", "operation:POST /transfers", "governs",
               Evidence("config", "/transfer_fee_pct"), "inferred")  # fmt: skip
    deps = g.dependents(["config_key:transfer_fee_pct"])
    path = deps["scenario:fz-01"]
    assert [(e.source, e.type, e.target) for e in path] == [
        ("scenario:fz-01", "exercises", "operation:POST /transfers"),
        ("config_key:transfer_fee_pct", "governs", "operation:POST /transfers"),
    ]
    assert not g.dependents(["operation:POST /transfers"]).get("config_key:transfer_fee_pct")
