"""M7-T2: the Knowledge benchmark, hints on and off over the same model output ($0)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("knowledge_benchmark", ROOT / "scripts" / "knowledge_benchmark.py")
kb = importlib.util.module_from_spec(spec)
sys.modules["knowledge_benchmark"] = kb
spec.loader.exec_module(kb)
cb = kb.cb

CHANGES = ["ca", "cb", "cc"]
ELEMENT = "attribute:TransferIn.note"
PATH = [{"from": "scenario:fz-01", "to": "operation:POST /transfers", "type": "exercises",
         "confidence": "explicit", "evidence": []}]  # fmt: skip


def _w(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _entry(sid: str, label: str, by: str) -> dict:
    return {"id": sid, "label": label, "decided_by": by, "elements": [ELEMENT], "path": PATH,
            "reason": "r", "quote": None, "hint": None}  # fmt: skip


def _impact(cid: str, entries: list[dict]) -> dict:
    return {"schema_version": "1.1", "change": cid, "kind": "api", "mode": "rules+model", "scenarios": entries,
            "unreached": [], "suspect": [], "inferred_edges": []}  # fmt: skip


@pytest.fixture
def bench(tmp_path, monkeypatch):
    """Three api changes that add one field. In ca and cb the model reran fz-01 and fz-03
    (both expect success, linked to the field) and their replays changed; in cc the model
    calls fz-01 untouched, the truth says rerun, and a rule invalidated fz-02."""
    monkeypatch.setattr(cb, "change_ids", lambda set_name=None: list(CHANGES))
    labels = {"ca": {"rerun": [{"id": "fz-01"}, {"id": "fz-03"}]}, "cb": {"rerun": [{"id": "fz-01"}, {"id": "fz-03"}]},
              "cc": {"rerun": [{"id": "fz-01"}], "invalidated": [{"id": "fz-02"}]}}  # fmt: skip
    monkeypatch.setattr(cb, "truth", lambda cid: {"new": [], **labels[cid]})
    for cid in CHANGES:
        flow = tmp_path / "replays" / cid
        _w(flow / "change.json", {"id": cid, "kind": "api", "items": [{"element": ELEMENT, "change": "added"}]})
        changed = "observation_changed" if cid != "cc" else "unchanged"
        _w(flow / "regression.json", {"change": cid, "scenarios": [{"id": s, "change": changed} for s in ("fz-01", "fz-03")]})
        run = tmp_path / "ecvt" / "run-01" / cid
        if cid == "cc":
            entries, answer = [_entry("fz-01", "untouched", "model"), _entry("fz-02", "invalidated", "rule")], {
                "invalidated": ["fz-02"], "rerun": []}
        else:
            entries, answer = [_entry("fz-01", "rerun", "model"), _entry("fz-03", "rerun", "model")], {
                "invalidated": [], "rerun": ["fz-01", "fz-03"]}
        _w(run / "impact.json", _impact(cid, entries))
        _w(run / "answer.json", {**answer, "ambiguous": [], "new": [], "cost_usd": 0.01, "ok": True})
    return tmp_path


def test_a_hint_raises_what_other_changes_saw_change_and_never_the_change_itself(bench):
    assert kb.derive(bench) == 3
    on = json.loads((bench / "knowledge" / "run-01" / "cc" / "answer.json").read_text())
    assert on["hinted"] == ["fz-01"] and on["rerun"] == ["fz-01"] and on["derived_from"] == "ecvt"
    assert on["cost_usd"] == 0.01  # a hint is $0
    learned = json.loads((bench / "knowledge" / "run-01" / "knowledge.json").read_text())
    (sig,) = learned["signatures"]
    assert sig == "api|added|exercises|success" and set(learned["signatures"][sig]) == set(CHANGES)
    impact = json.loads((bench / "knowledge" / "run-01" / "cc" / "impact.json").read_text())
    assert impact["knowledge"]["excluded"] == ["cc"]  # leave-one-change-out


def test_the_report_pairs_both_sides_of_one_run_and_scores_the_hints(bench):
    kb.derive(bench)
    summary = kb.report(bench)
    (row,) = summary["per_run"]
    assert row["off"]["recall"] == pytest.approx(5 / 6, abs=1e-3) and row["on"]["recall"] == 1.0
    assert row["off"]["precision"] == row["on"]["precision"] == 1.0
    assert row["hints"] == {"right": 1, "wrong": 0, "ambiguous": 0} and row["hint_precision"] == 1.0
    assert row["changes_hinted"] == ["cc"] and summary["recall_gain_runs"] == 1
    assert row["hintable"] == 1 and summary["cost_usd"] == 0.0 and (bench / "knowledge-summary.json").is_file()


def test_a_hint_the_truth_does_not_select_counts_against_it_and_ambiguous_is_apart():
    labels = {"rerun": [{"id": "a"}], "ambiguous": [{"id": "c"}]}
    assert kb.hint_counts(["a", "b", "c"], labels) == {"right": 1, "wrong": 1, "ambiguous": 1}


def test_a_change_that_failed_before_its_impact_keeps_its_answer_in_the_arm(bench):
    """M7-B: a change whose ingestion failed has an answer but no impact; derive skipped
    it, and the benchmark's report then failed on the missing answer."""
    run = bench / "ecvt" / "run-01" / "cb"
    (run / "impact.json").unlink()
    _w(run / "answer.json", {"invalidated": [], "rerun": [], "ambiguous": [], "new": [], "cost_usd": 0.0,
                             "ok": False, "error": "StructuredCallError"})  # fmt: skip
    assert kb.derive(bench) == 3
    kept = json.loads((bench / "knowledge" / "run-01" / "cb" / "answer.json").read_text())
    assert kept["ok"] is False and "hinted" not in kept
    assert kb.report(bench)["per_run"][0]["off"]["recall"] is not None


def test_derive_wants_every_replay_first(bench):
    (bench / "replays" / "cb" / "regression.json").unlink()
    with pytest.raises(SystemExit, match="no replay for cb"):
        kb.derive(bench)


def test_the_after_app_is_the_changes_own_or_the_main_app_with_its_config():
    assert kb.after_app("c2-history-endpoint") == (cb.CHANGES / "c2-history-endpoint", None)
    app, config = kb.after_app("c3-transfer-fee")
    assert app == cb.WALLET and config == cb.CHANGES / "c3-transfer-fee" / "config.yaml"
