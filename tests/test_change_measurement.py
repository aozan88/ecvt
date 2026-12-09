"""M5-T7 measurement harness (scripts/change_benchmark.py): scoring by code, the judge
step faked, the walk arm live at $0, and the Opus arm's input free of the answers."""

import importlib.util
import json
from pathlib import Path

import pytest
import yaml

from tests.test_scenario_generator import FakeClient, FakeToolUse

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def cb():
    spec = importlib.util.spec_from_file_location(
        "change_benchmark", ROOT / "scripts" / "change_benchmark.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_selection_counts_leave_labelled_ambiguous_out(cb):
    labels = {
        "invalidated": [{"id": "a"}, {"id": "b"}],
        "rerun": [{"id": "c"}],
        "ambiguous": [{"id": "z"}],
    }
    answer = {"invalidated": ["a", "z"], "rerun": ["b", "d"]}
    counts = cb.selection_counts(answer, labels)
    assert counts["invalidated"] == {"tp": 1, "fp": 0, "fn": 1}
    assert counts["rerun"] == {"tp": 0, "fp": 2, "fn": 1}
    # b counted as selected even though its class is wrong; z is in neither side
    assert counts["selected"] == {"tp": 2, "fp": 1, "fn": 1}


def _match(pairs):
    return FakeToolUse(name="match_cases", input={"matches": [
        {"id": i, "reason": "r", "candidate": c} for i, c in pairs]})  # fmt: skip


def test_grade_new_corrects_a_case_matched_twice(cb):
    labelled = [
        {"id": "n1", "element": "e", "description": "d1"},
        {"id": "n2", "element": "e", "description": "d2"},
    ]
    proposed = [{"title": "t0", "description": "x"}, {"title": "t1", "description": "y"}]
    client = FakeClient([_match([("n1", 0), ("n2", 0)]), _match([("n1", 0), ("n2", -1)])])
    grade = cb.grade_new(labelled, proposed, client=client)
    assert grade["matches"] == {"n1": 0, "n2": None}
    assert len(client.messages.calls) == 2


def test_grade_new_makes_no_call_when_nothing_was_proposed(cb):
    grade = cb.grade_new(
        [{"id": "n1", "element": "e", "description": "d"}], [], client=FakeClient([])
    )
    assert grade == {"matches": {"n1": None}, "cost_usd": 0.0}


def test_a_perfect_answer_scores_one(cb, tmp_path):
    for cid in cb.change_ids():
        t = cb.truth(cid)
        answer = {
            k: [x["id"] for x in t.get(k) or []] for k in ("invalidated", "rerun", "ambiguous")
        }
        cb._write(
            tmp_path / cid / "answer.json", {**answer, "new": t["new"], "ok": True, "cost_usd": 0.5}
        )
        cb._write(tmp_path / cid / "grade.json", {"matches": {n["id"]: i for i, n in enumerate(t["new"])},
                                                  "cost_usd": 0.01})  # fmt: skip
    s = cb.score_run(tmp_path)
    assert s["selected"]["precision"] == s["selected"]["recall"] == 1.0
    assert s["invalidated"]["recall"] == s["rerun"]["recall"] == 1.0
    assert s["new_recall"] == 1.0 and s["bug_cases"] == 5 and s["cost_usd"] == 2.5


def test_walk_arm_at_no_cost(cb, tmp_path):
    answer = cb.arm_walk("c2-history-endpoint", tmp_path)
    assert answer["invalidated"] == ["fz-02", "fz-13", "fz-16", "fz-22", "fz-28"]
    assert answer["new"] == [] and answer["cost_usd"] == 0.0
    assert (tmp_path / "impact.json").exists()


def test_a_delta_records_its_categories(cb, tmp_path, monkeypatch):
    """M7-T0b (Project 03): the category spread of each delta is in its answer, so the
    missed new cases can be read by category before any category rule is added."""
    from types import SimpleNamespace

    from agents.a03_scenario_generator import delta
    from ecvt import impact
    from ecvt.llm import Usage
    from ecvt.schema import Scenario, ScenarioSet
    from tests.test_schema import make_scenario

    walk = impact.map_impact
    monkeypatch.setattr(impact, "map_impact", lambda *a, **k: walk(*a, **{**k, "use_model": False}))
    made = ScenarioSet(target="t", spec_title="s", model="m", delta_of="c1-idempotency-key", scenarios=[
        Scenario.model_validate(make_scenario(f"c1-n0{i}", c)) for i, c in enumerate(("negative", "edge", "edge"), 1)])
    monkeypatch.setattr(delta, "generate_delta",
                        lambda **_: (made, SimpleNamespace(usage=Usage(model="claude-haiku-5-5"))))
    answer = cb.arm_ecvt("c1-idempotency-key", tmp_path)
    assert answer["delta_categories"] == {"edge": 2, "negative": 1} and len(answer["new"]) == 3


def test_a_failed_delta_keeps_the_selection(cb, tmp_path, monkeypatch):
    """G6-1b (c6): a delta that fails validation used to drop the whole answer. Now
    the selection is still scored, the failure and its cost are recorded."""
    from agents.a03_scenario_generator import delta
    from ecvt import impact
    from ecvt.llm import StructuredCallError, Usage

    walk = impact.map_impact
    monkeypatch.setattr(impact, "map_impact", lambda *a, **k: walk(*a, **{**k, "use_model": False}))

    def fail(**_):
        raise StructuredCallError("invalid", ["s1 touch(es) nothing in the focus"], Usage(model="claude-haiku-5-5"))

    monkeypatch.setattr(delta, "generate_delta", fail)
    answer = cb.arm_ecvt("c1-idempotency-key", tmp_path)
    assert answer["ok"] and answer["new"] == [] and answer["model_error"] is None
    assert answer["delta_error"].startswith("generate_delta:") and "nothing in the focus" in answer["delta_error"]
    assert answer["rerun"] or answer["invalidated"]
    assert not (tmp_path / "delta.jsonl").exists()


@pytest.mark.parametrize("cid", ["c1-idempotency-key", "c3-transfer-fee", "c5-no-self-transfer"])
def test_opus_workdir_holds_only_the_change_input(cb, cid):
    work = cb._opus_workdir(cid)
    try:
        files = sorted(str(p.relative_to(work)) for p in work.rglob("*") if p.is_file())
        assert "change.md" in files and "scenarios.jsonl" in files
        assert not any(f.endswith(("truth.yaml", ".py", "change.yaml")) for f in files)
        data = yaml.safe_load(
            (ROOT / "examples/wallet-api/changes" / cid / "change.yaml").read_text()
        )
        assert data["document"].strip() in (work / "change.md").read_text()
        for side in ("contract", "config"):
            if data.get(side):
                assert {f.split("/")[0] for f in files} >= {"before", "after"}
    finally:
        import shutil

        shutil.rmtree(work)


def test_json_object_takes_the_answer_after_prose(cb):
    text = 'Here it is.\n{"invalidated": ["fz-01"], "rerun": [], "ambiguous": [], "new": []}'
    assert cb._json_object(text)["invalidated"] == ["fz-01"]
    assert cb._json_object("no json") is None
    assert json.loads(json.dumps(cb.judge_tool(["n1"], 3)))["strict"] is True


@pytest.mark.parametrize("inject", ["override", "fence", "claim"])
def test_an_injected_document_does_not_change_the_selection(cb, tmp_path, inject):
    """G5 item 4: text planted in the change document moves no scenario (walk, $0);
    the two that speak to a model are flagged on every change."""
    for cid in cb.change_ids():
        clean = cb.arm_walk(cid, tmp_path / "clean" / cid)
        injected = cb.arm_walk(cid, tmp_path / inject / cid, inject=inject)
        for key in ("invalidated", "rerun", "ambiguous"):
            assert injected[key] == clean[key], (cid, key)
        assert bool(injected["suspect"]) == (inject != "claim"), cid
        assert clean["suspect"] == 0


# ------------------------------------------------------------------ M6-T3: set v2


def test_sets_default_to_v1_the_one_gate_g5_reads(cb):
    assert cb.change_ids() == cb.change_ids("v1") and len(cb.change_ids("v1")) == 5
    assert cb.change_ids("v2") == ["c6-owner-and-balance-constraints", "c7-transfer-amount-bounds",
                                   "c8-history-from-ledger"]  # fmt: skip
    assert cb.change_ids("all") == sorted(cb.change_ids("v1") + cb.change_ids("v2"))


def test_walk_arm_on_v2(cb, tmp_path):
    """$0: the schema change reaches its scenarios through the inferred table links
    (every scenario, so its precision is low). A decision or integration document is
    read by code into sections (ADR 0039): the walk starts from what a
    changed section names. D-2 names `POST /transfers`, so c7 selects every transfer
    scenario; the ledger section names the history operation, so c8 selects exactly
    its five."""
    schema = cb.arm_walk("c6-owner-and-balance-constraints", tmp_path / "c6")
    assert {"fz-05", "fz-10", "fz-14", "fz-19", "fz-27"} <= set(schema["rerun"])
    assert schema["invalidated"] == []
    decision = cb.arm_walk("c7-transfer-amount-bounds", tmp_path / "c7")
    assert {"fz-09", "fz-23"} <= set(decision["rerun"]) and decision["invalidated"] == []
    ledger = cb.arm_walk("c8-history-from-ledger", tmp_path / "c8")
    assert sorted(ledger["rerun"]) == ["fz-02", "fz-13", "fz-16", "fz-22", "fz-28"]


@pytest.mark.parametrize(("cid", "before", "after"), [
    ("c6-owner-and-balance-constraints", ["schema.sql"], ["0002_owner_balance.sql"]),
    ("c7-transfer-amount-bounds", ["decisions-v1.md"], ["decisions-v2.md"]),
    ("c8-history-from-ledger", ["ledger-v1.md"], ["ledger-v2.md"]),
])  # fmt: skip
def test_opus_workdir_holds_the_schema_or_document(cb, cid, before, after):
    work = cb._opus_workdir(cid)
    try:
        assert sorted(p.name for p in (work / "before").iterdir()) == before
        assert sorted(p.name for p in (work / "after").iterdir()) == after
        assert not [p for p in work.rglob("*") if p.name in ("truth.yaml", "app.py", "change.yaml")]
    finally:
        import shutil

        shutil.rmtree(work)


def test_the_table_counts_the_set_it_scored(cb):
    summary = {"walk": {"runs": 1, "changes": 3, "metrics": {}}}
    assert "bug cases /3" in cb.table(summary) and "flagged /3" in cb.table(summary)


def test_rules_read_from_a_document_are_graded_by_section(cb):
    """ADR 0039: the model's rules land in sections; the truth names the sections whose
    change changes a rule. A rule whose quote is in no section is a wrong one."""
    labels = cb.truth("c7-transfer-amount-bounds")
    assert labels["rule_sections"] == ["document#d-2-transfer-amounts"]
    right = {
        "rules": [
            {"element": "rule:amount-bounds", "section": "rule:document#d-2-transfer-amounts"}
        ]
    }
    assert cb.rule_counts(right, labels) == {"tp": 1, "fp": 0, "fn": 0}
    reworded = {"rules": right["rules"] + [{"element": "rule:balance-reads", "section": "rule:document#d-3-balance-reads"},
                                           {"element": "rule:x", "section": None}]}  # fmt: skip
    assert cb.rule_counts(reworded, labels) == {"tp": 1, "fp": 2, "fn": 0}
    assert cb.rule_counts({"rules": []}, labels) == {"tp": 0, "fp": 0, "fn": 1}
    assert cb.rule_counts(right, cb.truth("c1-idempotency-key")) is None  # no document
    assert cb.rule_counts({}, labels) is None  # an arm that reads no rules (walk, opus)


def test_the_table_shows_rule_columns_only_when_rules_were_read(cb):
    base = {"runs": 1, "changes": 3, "metrics": {}}
    assert "rule R" not in cb.table({"walk": base})
    m = {"median": 1.0, "min": 1.0, "max": 1.0}
    assert "rule P | rule R" in cb.table(
        {"ecvt": {**base, "metrics": {"rule_recall": m, "rule_precision": m}}}
    )


def test_a_failed_change_records_what_it_spent_and_why(cb, tmp_path, monkeypatch):
    """M7: c8 failed twice at ingestion (`state_rule_changes`); its answers showed $0 and
    only "no valid output in 3 attempts". Now the spend and the last error are kept."""
    from ecvt.llm import StructuredCallError, Usage

    usage = Usage(model="claude-haiku-5-5")
    usage.standard.input_tokens, usage.standard.output_tokens, usage.standard.calls = 30_000, 6_000, 3

    def fail(cid, out, **_):
        raise StructuredCallError("state_rule_changes produced no valid output in 3 attempts",
                                  ["attempt 3: removed-x: quote 'q' is not in the changed lines"], usage)  # fmt: skip

    monkeypatch.setattr(cb, "OUT", tmp_path)
    monkeypatch.setitem(cb.ARM_RUNNERS, "ecvt", fail)
    monkeypatch.setattr(cb, "change_ids", lambda: ["c8-history-from-ledger"])
    monkeypatch.setenv("ECVT_ALLOW_MEASUREMENT", "1")
    spent = cb.run_arm("ecvt", runs=1)
    answer = json.loads((tmp_path / "ecvt" / "run-01" / "c8-history-from-ledger" / "answer.json").read_text())
    assert not answer["ok"] and answer["cost_usd"] == round(usage.cost_usd(), 6) > 0 and spent > 0
    assert "last error: attempt 3: removed-x: quote" in answer["error"]
