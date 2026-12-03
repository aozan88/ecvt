"""M6-T2a: DocAdapter — decision and integration documents as `decision` and `rule`
nodes, with `inferred` edges to what each section names, by code, with line evidence."""

from pathlib import Path

import pytest

from ecvt.adapters import build_graph
from ecvt.adapters.docs import DocAdapter, sections
from ecvt.graph import Graph

ROOT = Path(__file__).resolve().parents[1]
WALLET = ROOT / "examples" / "wallet-api"
DOCS = ROOT / "tests" / "fixtures" / "docs"
DECISIONS = DOCS / "payments-decisions.md"
LEDGER = DOCS / "ledger-integration.md"


def _graph(**kw) -> Graph:
    return build_graph("wallet-api", spec=WALLET / "openapi.json", config=WALLET / "config.yaml",
                       docs=[DECISIONS], integration_docs=[LEDGER], root=ROOT, **kw)  # fmt: skip


def _edges(g: Graph, source: str) -> dict[tuple[str, str], tuple[str, list[str]]]:
    return {
        (e.type, e.target): (e.confidence, [x.pointer for x in e.evidence])
        for e in g.edges_from(source)
    }


def test_every_section_is_a_decision():
    g = _graph()
    decisions = sorted(n for n in g.nodes if n.startswith("decision:payments-decisions"))
    assert len(decisions) == 6  # the preamble and five headed sections
    d7 = g.nodes["decision:payments-decisions#d-7-self-transfers"].attrs
    assert (
        d7["title"] == "D-7 Self-transfers"
        and d7["kind"] == "decision"
        and d7["pointer"] == "/lines/5"
    )
    assert g.nodes["decision:ledger-integration#transfer-events"].attrs["kind"] == "integration"


def test_a_section_naming_fields_and_an_operation_constrains_them():
    g = _graph()
    rule = "rule:payments-decisions#d-7-self-transfers"
    assert g.nodes[rule].attrs["statement"].startswith("A transfer whose `from_account` equals")
    assert _edges(g, rule) == {
        ("constrains", "operation:POST /transfers"): ("inferred", ["/lines/10"]),
        ("constrains", "attribute:TransferIn.from_account"): ("inferred", ["/lines/9"]),
        ("constrains", "attribute:TransferIn.to_account"): ("inferred", ["/lines/9"]),
        ("constrains", "attribute:TransferIn.amount"): ("inferred", ["/lines/10"]),
    }
    decides = _edges(g, "decision:payments-decisions#d-7-self-transfers")
    assert decides == {("decides", rule): ("explicit", ["/lines/5"])}


def test_a_concrete_path_matches_its_template():
    g = _graph()
    assert ("constrains", "operation:GET /accounts/{account_id}/transactions") in _edges(
        g, "rule:payments-decisions#d-8-transfer-history-order"
    )


def test_a_setting_named_beside_an_operation_governs_it():
    """The link a settings file never states, and M5-T4 asked the model for."""
    g = _graph()
    assert _edges(g, "config_key:daily_transfer_limit") == {
        ("governs", "operation:POST /transfers"): ("inferred", ["/lines/22", "/lines/23"])
    }
    # and the walk now reaches the scenarios that call it, with no model call
    frozen = WALLET / "scenarios" / "frozen-v1.jsonl"
    walked = _graph(scenarios=frozen).dependents(["config_key:daily_transfer_limit"])
    assert "scenario:fz-01" in walked
    assert not build_graph("w", spec=WALLET / "openapi.json", config=WALLET / "config.yaml",
                           scenarios=frozen).dependents(["config_key:daily_transfer_limit"])  # fmt: skip


def test_a_section_naming_nothing_has_no_rule_and_bare_words_are_not_names():
    g = _graph()
    assert "rule:payments-decisions#d-10-team-rota" not in g.nodes
    assert "rule:payments-decisions#payments-decision-log" not in g.nodes  # "transfer" in prose
    # a field in backticks with no operation beside it links to every field of that name
    assert ("constrains", "attribute:AccountIn.owner") in _edges(
        g, "rule:payments-decisions#d-11-owner-names"
    )


def test_a_field_beside_an_operation_links_only_to_that_operations_fields(tmp_path):
    doc = tmp_path / "d.md"
    doc.write_text(
        "## Owners\n\nPOST /accounts keeps `owner` and `amount` as sent.\n", encoding="utf-8"
    )
    g = build_graph("w", spec=WALLET / "openapi.json", docs=[doc])
    targets = {t for _, t in _edges(g, "rule:d#owners")}
    assert targets == {
        "operation:POST /accounts",
        "attribute:AccountIn.owner",
    }  # no TransferIn.amount


def test_an_operation_the_contract_lacks_is_not_linked(tmp_path):
    doc = tmp_path / "d.md"
    doc.write_text(
        "## Refunds\n\nPOST /refunds is refused for closed accounts.\n", encoding="utf-8"
    )
    g = build_graph("w", spec=WALLET / "openapi.json", docs=[doc])
    assert "decision:d#refunds" in g.nodes and "rule:d#refunds" not in g.nodes


def test_two_builds_are_byte_identical(tmp_path):
    a = _graph().write(tmp_path / "a.json").read_bytes()
    b = _graph().write(tmp_path / "b.json").read_bytes()
    assert a == b and b'"doc_payments-decisions"' in a


def test_sections_split_on_headings_and_repeat_titles_stay_distinct():
    secs = sections("intro\n# A\nx\n## A\ny\n", "doc")
    assert [(s.slug, s.line) for s in secs] == [("", 1), ("a", 2), ("a-2", 4)]
    assert [s.slug for s in sections("# Only\ntext\n", "doc")] == ["only"]


def test_a_document_kind_is_checked():
    with pytest.raises(ValueError, match="kind must be one of"):
        DocAdapter(DECISIONS, kind="memo")


def test_ecvt_graph_reads_documents(tmp_path, capsys):
    from ecvt.cli import main

    out = tmp_path / "g.json"
    assert (
        main(["graph", "--docs", str(DECISIONS), "--integration-docs", str(LEDGER), "-o", str(out)])
        == 0
    )
    assert (
        "decision=9" in capsys.readouterr().out and "rule:payments-decisions#d-7" in out.read_text()
    )
