"""a09 Knowledge (M7-T1, ADR 0041): signatures learned from past change flows, and
hints that only raise the model's `untouched` to `rerun`."""

import json
from pathlib import Path

import pytest

from agents.a09_knowledge.agent import Knowledge, apply_hints, expectation, learn, signature
from ecvt.cli import main
from ecvt.impact import ImpactRecord

ROOT = Path(__file__).resolve().parents[1]
FROZEN = ROOT / "examples" / "wallet-api" / "scenarios" / "frozen-v1.jsonl"
PATH = [{"type": "exercises"}, {"type": "accepts"}]


def _flow(base: Path, cid: str, outcomes: dict[str, str], *, racy=()) -> Path:
    """A change flow as `ecvt impact --before-url --after-url` leaves it."""
    flow = base / f"change-{cid}"
    (flow / "before").mkdir(parents=True)
    (flow / "before" / "scenarios.jsonl").write_text(FROZEN.read_text())
    (flow / "change.json").write_text(json.dumps(
        {"id": cid, "items": [{"element": "attribute:TransferIn.amount", "change": "type"}]}))
    (flow / "impact.json").write_text(json.dumps({"change": cid, "kind": "contract", "scenarios": [
        {"id": sid, "elements": ["attribute:TransferIn.amount"], "path": PATH} for sid in outcomes]}))
    (flow / "regression.json").write_text(json.dumps({"scenarios": [
        {"id": sid, "change": c, "racy": sid in racy} for sid, c in outcomes.items()]}))
    return flow


def _impact(cid="cx", label="untouched", by="model") -> ImpactRecord:
    return ImpactRecord.model_validate({"change": cid, "kind": "contract", "mode": "rules+model", "scenarios": [
        {"id": "fz-01", "label": label, "decided_by": by, "reason": "r", "quote": "q",
         "elements": ["attribute:TransferIn.amount"], "path": PATH}]})  # fmt: skip


def test_expectation_and_signature():
    assert [expectation(c) for c in ([200], [201, 200], [400, 422], [200, 409], [])] == [
        "success", "success", "refusal", "mixed", "refusal"]
    entry = {"elements": ["attribute:X.a", "rule:c"], "path": PATH}
    assert signature("contract", {"attribute:X.a": "type"}, entry, "success") == \
        "contract|changed+type|exercises>accepts|success"
    assert signature("contract", {}, {"elements": [], "path": []}, "success") is None


def test_learn_reads_replayed_flows_and_skips_the_rest(tmp_path):
    a = _flow(tmp_path, "h1", {"fz-01": "newly_failing", "fz-02": "unchanged", "fz-03": "only_after"})
    b = _flow(tmp_path, "h2", {"fz-01": "observation_changed", "fz-02": "verdict_changed"}, racy={"fz-02"})
    (tmp_path / "change-p" ).mkdir()
    (tmp_path / "change-p" / "impact.json").write_text("{}")  # a prediction: nothing observed
    k = learn([a, b, tmp_path / "change-p"])
    assert k.sources == [a.as_posix(), b.as_posix()] and k.changes == ["h1", "h2"]
    [(sig, by_change)] = k.signatures.items()
    assert sig.startswith("contract|type|exercises>accepts|")
    assert by_change == {"h1": [2, 1], "h2": [1, 1]}  # only_after and racy left out
    assert k.stats(sig, exclude=["h1"]) == (1, 1, ["h2"])


def test_knowledge_round_trips(tmp_path):
    k = learn([_flow(tmp_path, "h1", {"fz-01": "newly_failing"})])
    back = Knowledge.read(k.write(tmp_path / "k.json"))
    assert back.signatures == k.signatures and back.sources == k.sources
    (tmp_path / "bad.json").write_text(json.dumps({"schema_version": "2.0", "signatures": {}}))
    with pytest.raises(ValueError, match="is not 1.1"):
        Knowledge.read(tmp_path / "bad.json")


def test_a_hint_raises_untouched_and_leaves_the_change_out(tmp_path):
    k = learn([_flow(tmp_path, cid, {"fz-01": "newly_failing", "fz-02": "newly_failing"})
               for cid in ("h1", "h2", "cx")])  # fmt: skip
    items, expect = {"attribute:TransferIn.amount": "type"}, {"fz-01": "success"}
    impact = apply_hints(_impact(), items, expect, k, source="k.json")
    [s] = impact.scenarios
    assert (s.label, s.decided_by, s.quote) == ("rerun", "hint", "q")
    assert s.hint["changes"] == ["h1", "h2"] and s.hint["seen"] == 4  # cx left out
    assert impact.knowledge == {"source": "k.json", "changes": ["h1", "h2"], "excluded": ["cx"],
                                "signatures": 1, "hints": 1}  # fmt: skip
    assert ImpactRecord.model_validate(impact.model_dump(mode="json")).scenarios[0].decided_by == "hint"


@pytest.mark.parametrize(("label", "by"), [("untouched", "walk"), ("rerun", "walk"), ("invalidated", "rule"),
                                           ("ambiguous", "model")])  # fmt: skip
def test_a_hint_never_touches_another_decision(tmp_path, label, by):
    k = learn([_flow(tmp_path, cid, {"fz-01": "newly_failing", "fz-02": "newly_failing"}) for cid in ("h1", "h2")])
    impact = apply_hints(_impact(label=label, by=by), {"attribute:TransferIn.amount": "type"},
                         {"fz-01": "success"}, k)  # fmt: skip
    assert (impact.scenarios[0].label, impact.scenarios[0].decided_by) == (label, by)
    assert impact.knowledge["hints"] == 0


def test_ecvt_knowledge_finds_flows_under_a_folder(tmp_path):
    _flow(tmp_path, "h1", {"fz-01": "newly_failing"})
    _flow(tmp_path, "h2", {"fz-01": "unchanged"})
    out = tmp_path / "k.json"
    assert main(["knowledge", str(tmp_path), "-o", str(out)]) == 0
    assert Knowledge.read(out).changes == ["h1", "h2"]
    assert main(["knowledge", str(tmp_path / "change-h1" / "before"), "-o", str(out)]) == 1


def test_ecvt_impact_records_the_knowledge_it_read(tmp_path, monkeypatch):
    monkeypatch.chdir(ROOT)
    _flow(tmp_path, "h1", {"fz-01": "newly_failing"})
    k = tmp_path / "k.json"
    assert main(["knowledge", str(tmp_path), "-o", str(k)]) == 0
    out = tmp_path / "impact.json"
    argv = ["impact", "--change", "examples/wallet-api/changes/c1-idempotency-key", "--scenarios", str(FROZEN),
            "--no-model", "--knowledge", str(k), "-o", str(out)]  # fmt: skip
    assert main(argv) == 0
    data = json.loads(out.read_text())
    assert data["schema_version"] == "1.1"
    assert data["knowledge"]["excluded"] == ["c1-idempotency-key"] and data["knowledge"]["hints"] == 0
    assert {s["decided_by"] for s in data["scenarios"]} <= {"rule", "walk"}  # no model, nothing to raise


def test_eval_dataset_runs_offline_and_meets_the_bar():
    from ecvt.evals import load_dataset, run_dataset

    path = ROOT / "agents" / "a09_knowledge" / "eval_dataset.jsonl"
    cases, _ = load_dataset(path)
    assert len(cases) == 16 and {c.scoring for c in cases} == {"python-check"}
    report = run_dataset(path, skip_judge=True)
    assert len(report.results) == 16 and all(r.passed for r in report.results), [r.detail for r in report.results]
