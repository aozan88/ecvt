"""Impact mapper (M5-T4, ADR 0029): rules and the graph walk decide what the contract
decides; the model links settings and rules and interprets the rest, quoting the
change document; without a model the walk alone answers. Offline: the model is faked."""

from pathlib import Path
from typing import Any

import pytest

from ecvt.adapters import build_graph
from ecvt.changes import ChangeItem, ChangeRecord, ingest_change
from ecvt.cli import main
from ecvt.impact import CLASSIFY_TOOL, LINK_TOOL, ImpactRecord, _conforms, map_impact
from ecvt.schema import read_scenarios_jsonl
from tests.test_scenario_generator import FakeClient, FakeToolUse

ROOT = Path(__file__).resolve().parents[1]
WALLET = ROOT / "examples" / "wallet-api"
CHANGES = WALLET / "changes"
FROZEN = WALLET / "scenarios" / "frozen-v1.jsonl"
SCENARIOS = read_scenarios_jsonl(FROZEN)
FEE_QUOTE = "Every accepted transfer now costs the source account a fee on top of the amount"


def _graph():
    return build_graph("wallet-api", spec=WALLET / "openapi.json", config=WALLET / "config.yaml", scenarios=FROZEN)


def _map(change: str | ChangeRecord, client=None, **kw) -> ImpactRecord:
    record = ingest_change(CHANGES / change) if isinstance(change, str) else change
    return map_impact(record, _graph(), SCENARIOS, use_model=client is not None, client=client, **kw)


def _transfer_callers() -> list[str]:
    deps = _graph().dependents(["operation:POST /transfers"])
    return sorted(n.split(":", 1)[1] for n in deps if n.startswith("scenario:"))


def _link(*links: dict[str, Any]) -> FakeToolUse:
    return FakeToolUse(name=LINK_TOOL, input={"links": list(links)})


def _classify(rows: list[dict[str, Any]]) -> FakeToolUse:
    return FakeToolUse(name=CLASSIFY_TOOL, input={"scenarios": rows})


def _rows(ids, overrides: dict[str, tuple[str, str]] | None = None) -> list[dict[str, Any]]:
    overrides = overrides or {}
    return [
        {"id": i, "class": overrides.get(i, ("untouched", ""))[0], "reason": "because",
         "quote": overrides.get(i, ("untouched", ""))[1]}
        for i in ids
    ]  # fmt: skip


# ------------------------------------------------------------------ rules and walk, no model


def test_c2_removed_operation_is_decided_by_rule():
    im = _map("c2-history-endpoint")
    assert im.mode == "rules-only" and im.usage is None
    assert im.ids("invalidated") == ["fz-02", "fz-13", "fz-16", "fz-22", "fz-28"]
    assert all(s.decided_by == "rule" for s in im.scenarios if s.label == "invalidated")
    assert im.unreached == ["attribute:GET /transactions#query.account_id", "operation:GET /transactions"]
    fz22 = next(s for s in im.scenarios if s.id == "fz-22")
    assert fz22.path == [{
        "from": "scenario:fz-22", "to": "operation:GET /accounts/{account_id}/transactions",
        "type": "exercises", "confidence": "explicit", "evidence": [{"source": "scenarios", "pointer": "/21/action"}],
    }]  # fmt: skip


def test_c1_optional_field_leaves_callers_to_the_walk():
    im = _map("c1-idempotency-key")
    assert im.ids("rerun") == _transfer_callers() and len(im.ids("rerun")) == 22
    assert {s.decided_by for s in im.scenarios if s.label == "rerun"} == {"walk"}
    assert all(s.path[-1]["to"] == "operation:POST /transfers" for s in im.scenarios if s.label == "rerun")
    assert all(s.path == [] for s in im.scenarios if s.label == "untouched")


@pytest.mark.parametrize(
    ("change", "unreached"),
    [("c3-transfer-fee", "config_key:transfer_fee_pct"), ("c5-no-self-transfer", "rule:c5-no-self-transfer")],
)
def test_without_a_model_settings_and_rules_reach_nothing(change, unreached):
    im = _map(change)
    assert im.counts()["untouched"] == 28 and im.unreached == [unreached]


# ------------------------------------------------------------------ contract rules


def _record(*items: ChangeItem) -> ChangeRecord:
    return ChangeRecord(id="t", kind="api", title="t", document="t", diffed=["contract"], items=list(items))


def _item(element: str, change: str, before=None, after=None) -> ChangeItem:
    return ChangeItem(kind="api", element=element, change=change, before=before, after=after, pointer="/x")


def test_type_change_invalidates_senders_of_a_value_that_no_longer_fits():
    im = _map(_record(_item("attribute:TransferIn.amount", "type", "number", "string")))
    fz01 = next(s for s in im.scenarios if s.id == "fz-01")  # sends amount 30
    assert (fz01.label, fz01.decided_by) == ("invalidated", "rule")
    assert fz01.path[0]["to"] == "attribute:TransferIn.amount"


def test_type_change_that_still_fits_is_a_rerun():
    im = _map(_record(_item("attribute:TransferIn.amount", "type", "number", "number | string")))
    senders = [s for s in im.scenarios if s.path and s.path[0]["to"] == "attribute:TransferIn.amount"]
    assert senders and {s.label for s in senders} <= {"rerun", "invalidated"}
    assert next(s for s in im.scenarios if s.id == "fz-01").label == "rerun"


def test_new_required_field_invalidates_requests_expecting_success():
    im = _map(_record(_item("attribute:TransferIn.memo", "added", None, {"required": True, "entity": "TransferIn"})))
    by_id = {s.id: s for s in im.scenarios}
    for sid in _transfer_callers():
        scenario = next(s for s in SCENARIOS if s.id == sid)
        ok = any(200 <= c < 300 for c in scenario.expectation.expected_status)
        assert by_id[sid].label == ("invalidated" if ok else "rerun"), sid


def test_removed_field_invalidates_its_senders():
    im = _map(_record(_item("attribute:TransferIn.amount", "removed")))
    assert "fz-01" in im.ids("invalidated")
    assert "sends `TransferIn.amount`" in next(s for s in im.scenarios if s.id == "fz-01").reason


@pytest.mark.parametrize(
    ("value", "type_name", "enum", "ok"),
    [(30, "number", None, True), (30.5, "integer", None, False), (True, "integer", None, False),
     ("{amt}", "integer", None, None), ("x", "string | null", None, True), (None, "string | null", None, True),
     ("EUR", "string", ["TRY"], False), ("TRY", "string", ["TRY"], True), ([1], "array<number>", None, True),
     (1, "any", None, None)],
)  # fmt: skip
def test_conforms(value, type_name, enum, ok):
    assert _conforms(value, type_name, enum) is ok


# ------------------------------------------------------------------ with the model (faked)


def test_c3_model_links_the_setting_and_classifies_the_callers():
    callers = _transfer_callers()
    client = FakeClient([
        _link({"from": "config_key:transfer_fee_pct", "to": "operation:POST /transfers", "quote": FEE_QUOTE}),
        _classify(_rows(callers, {"fz-01": ("invalidated", "fee = 1.5% of the amount"),
                                  "fz-03": ("ambiguous", "rounded half-up to the cent")})),
    ])  # fmt: skip
    im = _map("c3-transfer-fee", client)
    assert im.mode == "rules+model" and im.usage["calls"] == 2
    assert im.inferred_edges == [{"from": "config_key:transfer_fee_pct", "to": "operation:POST /transfers",
                                  "type": "governs", "confidence": "inferred", "quote": FEE_QUOTE}]  # fmt: skip
    assert im.ids("invalidated") == ["fz-01"] and im.ids("ambiguous") == ["fz-03"]
    fz01 = next(s for s in im.scenarios if s.id == "fz-01")
    assert fz01.decided_by == "model" and fz01.quote == "fee = 1.5% of the amount"
    assert fz01.path[-1] == {"from": "config_key:transfer_fee_pct", "to": "operation:POST /transfers",
                             "type": "governs", "confidence": "inferred",
                             "evidence": [{"source": "change", "pointer": "/document"}]}  # fmt: skip
    assert im.unreached == []
    link_prompt = client.messages.calls[0]["messages"][0]["content"]
    assert "percent of each transfer charged to the source" in link_prompt  # the config comment
    classify_prompt = client.messages.calls[1]["messages"][0]["content"]
    assert "traces" not in classify_prompt and "truth" not in classify_prompt.lower()


def test_c5_rule_constrains_an_operation():
    callers = _transfer_callers()
    quote = "a transfer whose `from_account` equals its `to_account` is refused with 422"
    client = FakeClient([
        _link({"from": "rule:c5-no-self-transfer", "to": "operation:POST /transfers", "quote": quote}),
        _classify(_rows(callers, {"fz-05": ("rerun", quote)})),
    ])  # fmt: skip
    im = _map("c5-no-self-transfer", client)
    assert im.inferred_edges[0]["type"] == "constrains"
    assert im.ids("rerun") == ["fz-05"]
    assert next(s for s in im.scenarios if s.id == "fz-05").path[-1]["from"] == "rule:c5-no-self-transfer"


def test_a_quote_not_in_the_document_is_sent_back():
    callers = _transfer_callers()
    bad = {"from": "config_key:transfer_fee_pct", "to": "operation:POST /transfers", "quote": "fees apply"}
    good = {**bad, "quote": FEE_QUOTE}
    client = FakeClient([_link(bad), _link(good), _classify(_rows(callers))])
    im = _map("c3-transfer-fee", client)
    assert im.usage["calls"] == 3 and im.counts()["untouched"] == 28


def test_every_candidate_must_be_classified_once():
    callers = _transfer_callers()
    client = FakeClient([_classify(_rows(callers[1:])), _classify(_rows(callers))])
    im = _map("c1-idempotency-key", client)
    assert im.usage["calls"] == 2
    assert "exactly once" in str(client.messages.calls[1]["messages"][-1]["content"])
    assert {s.decided_by for s in im.scenarios if s.id in callers} == {"model"}


@pytest.mark.parametrize(("document", "paraphrase", "source"), [
    (lambda: ingest_change(CHANGES / "c6-owner-and-balance-constraints").evidence_text(),
     "a negative initial balance is refused", "is refused (a negative initial balance"),
    (lambda: (CHANGES / "c8-history-from-ledger" / "ledger-v2.md").read_text(encoding="utf-8"),
     "The transaction history is answered from the ledger.", "is answered from the ledger"),
])  # fmt: skip
def test_a_paraphrased_quote_is_answered_with_the_closest_verbatim_text(document, paraphrase, source):
    """M7-T0 (c6 2/10, c8 1/10, measured 2026-12-08): the model paraphrased the document
    and was told only that the quote is not verbatim, three times. The correction now
    gives the closest passage, verbatim, so it can be copied; the check is unchanged."""
    from ecvt.impact import _quote_problem, _quoted

    text = document()
    why = _quote_problem(paraphrase, text, [])
    assert why.startswith("not in the change document, verbatim; closest: ")
    closest = why.split("closest: ", 1)[1][1:-1]
    assert source in closest and _quoted(closest, text)


def test_a_rejected_quote_is_named_in_the_correction():
    """M7-T0 (c6 failed 2/10 with "quote … verbatim, for fz-14"): the error named the
    scenario but not the quote, so neither the model nor the record showed what failed."""
    callers = _transfer_callers()
    bad = _rows(callers, {callers[0]: ("rerun", "VARCHAR(32)")})
    good = _rows(callers, {callers[0]: ("rerun", "takes a new optional body field")})
    client = FakeClient([_classify(bad), _classify(good)])
    _map("c1-idempotency-key", client)
    correction = str(client.messages.calls[1]["messages"][-1]["content"])
    assert f"{callers[0]}: 'VARCHAR(32)' (not in the change document, verbatim)" in correction


def test_a_failed_classification_keeps_the_walks_answer():
    """G6-1b: c8 failed 3 of 10 in classify_scenarios and lost its whole answer.
    Now the candidates keep `rerun`, the failure is recorded, and its cost counts."""
    callers = _transfer_callers()
    client = FakeClient([_classify(_rows(callers[1:]))] * 3)  # never valid
    im = _map("c1-idempotency-key", client)
    assert im.mode == "rules+model" and im.usage["calls"] == 3
    assert im.model_error.startswith("classify_scenarios:") and "exactly once" in im.model_error
    assert im.ids("rerun") == callers
    assert all("the walk's answer stands" in s.reason for s in im.scenarios if s.label == "rerun")


def test_model_is_not_called_when_rules_decide_everything():
    client = FakeClient([])
    im = _map("c2-history-endpoint", client)
    assert im.usage is None and client.messages.calls == []
    assert len(im.ids("invalidated")) == 5


# ------------------------------------------------------------------ CLI


def test_cli_impact(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(ROOT)
    out = tmp_path / "impact.json"
    argv = ["impact", "--change", "examples/wallet-api/changes/c2-history-endpoint",
            "--scenarios", str(FROZEN), "--no-model", "-o", str(out)]  # fmt: skip
    assert main(argv) == 0
    assert "invalidated=5" in capsys.readouterr().out
    assert ImpactRecord.model_validate_json(out.read_text()).ids("invalidated")[0] == "fz-02"
