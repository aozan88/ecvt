"""Owner and department on graph nodes (ADR 0042, M7-T3a): optional, a list, every
value with its source and confidence; explicit from a map, the contract or a
document, inferred only through `has_attribute`."""

import json
from pathlib import Path

import pytest
import yaml

from ecvt.adapters import build_graph
from ecvt.changes import diff_contract
from ecvt.cli import main
from ecvt.graph import SCHEMA_VERSION, Graph, GraphError
from ecvt.ownership import values
from ecvt.settings import load_settings, ownership_map

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "examples" / "wallet-api" / "openapi.json"


def _spec(tmp_path: Path, name: str = "openapi.json") -> Path:
    spec = json.loads(SPEC.read_text())
    spec["paths"]["/transfers"]["post"]["x-owner"] = ["payments-team", "ledger-team"]
    spec["components"]["schemas"]["TransferIn"]["x-department"] = "Finance"
    out = tmp_path / name
    out.write_text(json.dumps(spec))
    return out


def _owners(g: Graph, nid: str, field: str = "owner") -> list[dict]:
    return g.nodes[nid].attrs.get(field) or []


def test_the_contract_names_owners_explicitly(tmp_path):
    g = build_graph("w", spec=_spec(tmp_path), root=tmp_path)
    owners = _owners(g, "operation:POST /transfers")
    assert [o["value"] for o in owners] == ["ledger-team", "payments-team"]  # a list, sorted
    assert {o["confidence"] for o in owners} == {"explicit"}
    assert owners[0]["evidence"] == [{"source": "openapi", "pointer": "/paths/~1transfers/post/x-owner"}]
    assert values(g.nodes["entity:TransferIn"].attrs, "department") == ["Finance"]
    assert "owner" not in g.nodes["operation:GET /accounts/{account_id}/transactions"].attrs  # optional


def test_an_attribute_inherits_from_its_entity_only_through_has_attribute(tmp_path):
    g = build_graph("w", spec=_spec(tmp_path), root=tmp_path)
    [dept] = _owners(g, "attribute:TransferIn.amount", "department")
    assert dept["value"] == "Finance" and dept["confidence"] == "inferred"
    assert dept["via"] == "entity:TransferIn"
    assert {"source": "openapi", "pointer": "/components/schemas/TransferIn/x-department"} in dept["evidence"]
    # an operation's owner does not flow to what it accepts
    assert "owner" not in g.nodes["attribute:TransferIn.amount"].attrs


def test_an_explicit_value_wins_over_an_inherited_one(tmp_path):
    spec = json.loads(_spec(tmp_path).read_text())
    spec["components"]["schemas"]["TransferIn"]["properties"]["amount"]["x-department"] = "Treasury"
    (tmp_path / "openapi.json").write_text(json.dumps(spec))
    g = build_graph("w", spec=tmp_path / "openapi.json", root=tmp_path)
    assert values(g.nodes["attribute:TransferIn.amount"].attrs, "department") == ["Finance"]  # a property's x- is not read
    mapping = tmp_path / "owners.yaml"
    mapping.write_text(yaml.safe_dump({"entries": [{"nodes": "attribute:TransferIn.amount", "department": "Treasury"}]}))
    g = build_graph("w", spec=tmp_path / "openapi.json", ownership=mapping, root=tmp_path)
    [dept] = _owners(g, "attribute:TransferIn.amount", "department")
    assert (dept["value"], dept["confidence"]) == ("Treasury", "explicit") and "via" not in dept


def test_the_ownership_map_matches_node_ids(tmp_path):
    mapping = tmp_path / "owners.yaml"
    mapping.write_text(yaml.safe_dump({"entries": [
        {"nodes": ["operation:* /transfers*"], "owner": "payments-team", "department": ["Finance", "Ops"]},
        {"nodes": "operation:GET /accounts/*", "owner": "accounts-team"},
    ]}))  # fmt: skip
    g = build_graph("w", spec=SPEC, ownership=mapping, root=tmp_path)
    assert values(g.nodes["operation:POST /transfers"].attrs, "owner") == ["payments-team"]
    assert values(g.nodes["operation:POST /transfers"].attrs, "department") == ["Finance", "Ops"]
    assert "owner" not in g.nodes["operation:POST /accounts"].attrs
    assert values(g.nodes["operation:GET /accounts/{account_id}/balance"].attrs, "owner") == ["accounts-team"]
    [owner] = _owners(g, "operation:POST /transfers")
    assert owner["evidence"] == [{"source": "ownership_map", "pointer": "/entries/0/owner"}]
    assert g.sources["ownership_map"].kind == "ownership" and g.sources["ownership_map"].path == "owners.yaml"


def test_a_map_value_and_a_contract_value_merge_their_evidence(tmp_path):
    mapping = tmp_path / "owners.yaml"
    mapping.write_text(yaml.safe_dump({"entries": [{"nodes": "operation:POST /transfers", "owner": "payments-team"}]}))
    g = build_graph("w", spec=_spec(tmp_path), ownership=mapping, root=tmp_path)
    [payments] = [o for o in _owners(g, "operation:POST /transfers") if o["value"] == "payments-team"]
    assert {e["source"] for e in payments["evidence"]} == {"openapi", "ownership_map"}


def test_a_pattern_that_matches_nothing_is_a_warning(tmp_path):
    mapping = tmp_path / "owners.yaml"
    mapping.write_text(yaml.safe_dump({"entries": [{"nodes": "operation:DELETE /gone", "owner": "x"}]}))
    with pytest.warns(UserWarning, match="matches no node"):
        build_graph("w", spec=SPEC, ownership=mapping, root=tmp_path)


@pytest.mark.parametrize("entries", [
    [{"owner": "x"}],  # no nodes
    [{"nodes": "operation:*"}],  # no owner or department
    [{"nodes": "operation:*", "owner": ""}],
    [{"nodes": "operation:*", "owner": {"name": "x"}}],
])  # fmt: skip
def test_a_malformed_map_entry_is_refused(tmp_path, entries):
    mapping = tmp_path / "owners.yaml"
    mapping.write_text(yaml.safe_dump({"entries": entries}))
    with pytest.raises(GraphError, match=r"entries\[0\]"):
        build_graph("w", spec=SPEC, ownership=mapping, root=tmp_path)


def test_a_document_owner_line_owns_its_section_or_the_whole_document(tmp_path):
    doc = tmp_path / "fees.md"
    doc.write_text(
        "Owner: platform-team\n\n"
        "# Transfer fee\n"
        "Department: Finance, Treasury\n"
        "POST /transfers charges `transfer_fee_pct` of the amount.\n\n"
        "# Notes\nNothing named here.\n"
    )
    g = build_graph("w", spec=SPEC, config=SPEC.parent / "config.yaml", docs=[doc], root=tmp_path)
    for nid in ("decision:fees#transfer-fee", "rule:fees#transfer-fee"):
        assert values(g.nodes[nid].attrs, "department") == ["Finance", "Treasury"], nid
        assert values(g.nodes[nid].attrs, "owner") == ["platform-team"], nid
    assert values(g.nodes["decision:fees#notes"].attrs, "owner") == ["platform-team"]
    assert "department" not in g.nodes["decision:fees#notes"].attrs
    [dept] = _owners(g, "decision:fees#transfer-fee", "department")[:1]
    assert dept["evidence"] == [{"source": "doc_fees", "pointer": "/lines/4"}]
    # the rule's statement still skips the line
    assert "Department" not in g.nodes["rule:fees#transfer-fee"].attrs["statement"]


def test_an_owner_is_never_a_change_to_the_contract(tmp_path):
    assert diff_contract(SPEC, _spec(tmp_path)) == []


def test_the_graph_file_round_trips_ownership(tmp_path):
    g = build_graph("w", spec=_spec(tmp_path), root=tmp_path)
    path = g.write(tmp_path / "graph.json")
    data = json.loads(path.read_text())
    assert data["schema_version"] == SCHEMA_VERSION == "1.2"
    back = Graph.read(path)
    assert back.nodes["operation:POST /transfers"].attrs["owner"] == g.nodes["operation:POST /transfers"].attrs["owner"]
    data["schema_version"] = "1.1"  # an older graph is still read
    assert Graph.from_dict(data).nodes


def test_the_settings_name_the_map(tmp_path):
    assert load_settings(root=tmp_path)["ownership"]["map"] is None
    assert ownership_map(load_settings(root=tmp_path)) is None
    (tmp_path / "ecvt-settings.local.yaml").write_text("ownership:\n  map: /nowhere/owners.yaml\n")
    with pytest.raises(ValueError, match="ownership.map: no file"):
        ownership_map(load_settings(root=tmp_path))
    mapping = tmp_path / "owners.yaml"
    mapping.write_text("entries: []\n")
    (tmp_path / "ecvt-settings.local.yaml").write_text(f"ownership:\n  map: {mapping}\n")
    assert ownership_map(load_settings(root=tmp_path)) == mapping


def test_ecvt_graph_takes_an_ownership_map(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    mapping = tmp_path / "owners.yaml"
    mapping.write_text(yaml.safe_dump({"entries": [{"nodes": "operation:POST /transfers", "owner": "payments-team"}]}))
    out = tmp_path / "graph.json"
    assert main(["graph", "--target", str(SPEC.parent), "--ownership", str(mapping), "-o", str(out)]) == 0
    nodes = {n["id"]: n for n in json.loads(out.read_text())["nodes"]}
    assert [o["value"] for o in nodes["operation:POST /transfers"]["attrs"]["owner"]] == ["payments-team"]
