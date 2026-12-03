"""Change ingestion (M5-T3, ADR 0027): a change folder becomes a typed record whose
elements are domain-graph node ids, and nothing the diff does not model is dropped."""

import copy
import json
from pathlib import Path

import pytest
import yaml

from ecvt.adapters import build_graph
from ecvt.changes import ChangeRecord, diff_config, diff_contract, ingest_change
from ecvt.cli import main

ROOT = Path(__file__).resolve().parents[1]
WALLET = ROOT / "examples" / "wallet-api"
CHANGES = WALLET / "changes"
SPEC = json.loads((WALLET / "openapi.json").read_text())


def _spec_pair(tmp_path: Path, edit) -> tuple[Path, Path]:
    after = copy.deepcopy(SPEC)
    edit(after)
    (tmp_path / "before.json").write_text(json.dumps(SPEC))
    (tmp_path / "after.json").write_text(json.dumps(after))
    return tmp_path / "before.json", tmp_path / "after.json"


def _diff(tmp_path, edit) -> list[tuple]:
    return [(i.change, i.element, i.before, i.after) for i in diff_contract(*_spec_pair(tmp_path, edit))]


def _shape(items) -> list[tuple]:
    return [(i.change, i.element) for i in items]


# ------------------------------------------------------------------ the benchmark's changes


def test_c1_adds_an_optional_field():
    r = ingest_change(CHANGES / "c1-idempotency-key", root=ROOT)
    assert (r.kind, r.diffed) == ("api", ["contract"])
    (item,) = r.items
    assert (item.change, item.element) == ("added", "attribute:TransferIn.idempotency_key")
    assert item.after["required"] is False and item.after["type"] == "string | null"
    assert item.pointer == "/components/schemas/TransferIn/properties/idempotency_key"


def test_c2_moves_an_operation():
    r = ingest_change(CHANGES / "c2-history-endpoint", root=ROOT)
    assert sorted(_shape(r.items)) == [
        ("added", "attribute:GET /transactions#query.account_id"),
        ("added", "operation:GET /transactions"),
        ("removed", "attribute:GET /accounts/{account_id}/transactions#path.account_id"),
        ("removed", "operation:GET /accounts/{account_id}/transactions"),
    ]


@pytest.mark.parametrize(
    ("change", "key", "before", "after"),
    [("c3-transfer-fee", "transfer_fee_pct", 0, 1.5), ("c4-daily-limit", "daily_transfer_limit", None, 500)],
)
def test_config_changes_one_value(change, key, before, after):
    r = ingest_change(CHANGES / change, root=ROOT)
    assert r.diffed == ["config"]
    assert [(i.change, i.element, i.before, i.after) for i in r.items] == [
        ("value", f"config_key:{key}", before, after)
    ]
    assert [s.path for s in r.sources] == [
        "examples/wallet-api/config.yaml",
        f"examples/wallet-api/changes/{change}/config.yaml",
    ]


def test_a_business_rule_is_its_document_only():
    r = ingest_change(CHANGES / "c5-no-self-transfer", root=ROOT)
    assert (r.kind, r.diffed, r.items, r.sources) == ("business_rule", [], [], [])
    assert "422" in r.document


@pytest.mark.parametrize("change", ["c1-idempotency-key", "c2-history-endpoint", "c3-transfer-fee"])
def test_every_element_is_a_graph_node(change):
    data = yaml.safe_load((CHANGES / change / "change.yaml").read_text())
    side = "contract" if "contract" in data else "config"
    before = (CHANGES / change / data[side]["before"]).resolve()
    after = (CHANGES / change / data[side]["after"]).resolve()
    spec_b, spec_a = (WALLET / "openapi.json", after) if side == "contract" else (WALLET / "openapi.json",) * 2
    nodes = set(build_graph("w", spec=spec_b, config=before if side == "config" else None).nodes)
    nodes |= set(build_graph("w", spec=spec_a, config=after if side == "config" else None).nodes)
    for item in ingest_change(CHANGES / change).items:
        assert item.element in nodes


def test_record_is_byte_identical_and_round_trips(tmp_path):
    a = ingest_change(CHANGES / "c2-history-endpoint", root=ROOT).write(tmp_path / "a.json")
    b = ingest_change(CHANGES / "c2-history-endpoint", root=ROOT).write(tmp_path / "b.json")
    assert a.read_bytes() == b.read_bytes()
    assert ChangeRecord.model_validate_json(a.read_text()).id == "c2-history-endpoint"


# ------------------------------------------------------------------ the OpenAPI diff


def _transfer(spec):
    return spec["components"]["schemas"]["TransferIn"]


def test_type_change(tmp_path):
    def edit(s):
        _transfer(s)["properties"]["amount"]["type"] = "integer"

    assert _diff(tmp_path, edit) == [("type", "attribute:TransferIn.amount", "number", "integer")]


def test_required_change_explains_the_required_list(tmp_path):
    def edit(s):
        _transfer(s)["required"].remove("amount")

    assert _diff(tmp_path, edit) == [("required", "attribute:TransferIn.amount", True, False)]


def test_enum_change_is_not_also_a_type_change(tmp_path):
    paths = []
    for values in (["TRY"], ["TRY", "EUR"]):
        spec = copy.deepcopy(SPEC)
        _transfer(spec)["properties"]["currency"] = {"type": "string", "enum": values}
        paths.append(tmp_path / f"{len(values)}.json")
        paths[-1].write_text(json.dumps(spec))
    assert [(i.change, i.element, i.before, i.after) for i in diff_contract(*paths)] == [
        ("enum", "attribute:TransferIn.currency", ["TRY"], ["TRY", "EUR"])
    ]


def test_parameter_required_change(tmp_path):
    def edit(s):
        s["paths"]["/accounts/{account_id}/balance"]["get"]["parameters"][0]["required"] = False

    element = "attribute:GET /accounts/{account_id}/balance#path.account_id"
    assert _diff(tmp_path, edit) == [("required", element, True, False)]


def test_new_entity_brings_its_attributes(tmp_path):
    def edit(s):
        s["components"]["schemas"]["Limit"] = {
            "type": "object", "properties": {"daily": {"type": "number"}}, "required": ["daily"],
        }  # fmt: skip

    assert [(c, e) for c, e, _b, _a in _diff(tmp_path, edit)] == [
        ("added", "attribute:Limit.daily"),
        ("added", "entity:Limit"),
    ]


def test_what_is_not_modelled_is_unsupported_not_dropped(tmp_path):
    def edit(s):
        op = s["paths"]["/transfers"]["post"]
        op["summary"] = "Move money"
        op["responses"]["409"] = {"description": "Conflict"}
        _transfer(s)["properties"]["amount"]["exclusiveMinimum"] = 0
        s["info"]["version"] = "2.0.0"

    got = diff_contract(*_spec_pair(tmp_path, edit))
    assert {i.change for i in got} == {"unsupported"}
    assert {(i.element, i.pointer) for i in got} == {
        ("operation:POST /transfers", "/paths/~1transfers/post/summary"),
        ("operation:POST /transfers", "/paths/~1transfers/post/responses/409/description"),
        ("attribute:TransferIn.amount", "/components/schemas/TransferIn/properties/amount/exclusiveMinimum"),
        (None, "/info/version"),
    }


def test_identical_documents_have_no_items(tmp_path):
    assert diff_contract(*_spec_pair(tmp_path, lambda s: None)) == []


# ------------------------------------------------------------------ the config diff


def test_config_added_removed_nested_and_typed(tmp_path):
    (tmp_path / "a.yaml").write_text("fee: 1\nlimits:\n  daily: 500\nold: x  # gone\n")
    (tmp_path / "b.json").write_text(json.dumps({"fee": "1", "limits": {"daily": 500, "weekly": 2000}}))
    items = diff_config(tmp_path / "a.yaml", tmp_path / "b.json")
    got = [(i.change, i.element, i.before, i.after, i.pointer) for i in items]
    assert got == [
        ("value", "config_key:fee", 1, "1", "/fee"),
        ("added", "config_key:limits.weekly", None, 2000, "/limits/weekly"),
        ("removed", "config_key:old", "x", None, "/old"),
    ]


def test_config_comments_are_not_compared(tmp_path):
    (tmp_path / "a.yaml").write_text("fee: 1  # percent\n")
    (tmp_path / "b.yaml").write_text("fee: 1  # per cent of the amount\n")
    assert diff_config(tmp_path / "a.yaml", tmp_path / "b.yaml") == []


# ------------------------------------------------------------------ CLI


def test_cli_change(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(ROOT)
    out = tmp_path / "c3.json"
    assert main(["change", "examples/wallet-api/changes/c3-transfer-fee", "-o", str(out)]) == 0
    assert "value=1" in capsys.readouterr().out
    assert ChangeRecord.model_validate_json(out.read_text()).items[0].after == 1.5
    assert main(["change", str(tmp_path / "missing")]) == 1
