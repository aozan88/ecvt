"""Hybrid selection (M7-T1b): the walk's candidates stay `rerun`; the model only takes
one out with a quote that puts it outside the change, or marks it invalidated with a
quote it contradicts. Offline: the model is faked."""

import importlib.util
from pathlib import Path

import pytest

from ecvt.changes import ingest_change
from ecvt.cli import main
from ecvt.impact import CLASSIFY_SYSTEM, FILTER_SYSTEM, FILTER_TOOL, map_impact
from ecvt.settings import SpendDisabled
from tests.test_impact import CHANGES, FROZEN, SCENARIOS, _graph, _transfer_callers
from tests.test_scenario_generator import FakeClient, FakeToolUse

ROOT = Path(__file__).resolve().parents[1]
SCOPE = "requests without a key are processed every time they arrive, exactly as before"
CONFLICT = "The same key with a different body is refused with 409"


def _filter(rows) -> FakeToolUse:
    return FakeToolUse(name=FILTER_TOOL, input={"scenarios": rows})


def _rows(ids, overrides=None):
    overrides = overrides or {}
    return [{"id": i, "class": overrides.get(i, ("rerun", ""))[0], "reason": "because",
             "quote": overrides.get(i, ("rerun", ""))[1]} for i in ids]  # fmt: skip


def _hybrid(client):
    return map_impact(ingest_change(CHANGES / "c1-idempotency-key"), _graph(), SCENARIOS,
                      use_model=True, client=client, selection="hybrid")  # fmt: skip


def test_the_model_filters_the_walks_candidates():
    callers = _transfer_callers()
    out, bad = callers[0], callers[1]
    client = FakeClient([_filter(_rows(callers, {out: ("untouched", SCOPE), bad: ("invalidated", CONFLICT)}))])
    im = _hybrid(client)
    assert im.mode == "rules+filter"
    by_id = {s.id: s for s in im.scenarios}
    assert (by_id[out].label, by_id[out].decided_by, by_id[out].quote) == ("untouched", "model", SCOPE)
    assert by_id[bad].label == "invalidated"
    kept = [s for s in callers if s not in (out, bad)]
    assert all(by_id[s].label == "rerun" and by_id[s].quote is None for s in kept)  # kept without a quote
    call = client.messages.calls[0]
    system = " ".join(call["system"][0]["text"].split())
    assert "A link to a changed element is not enough to keep it" in system and "ambiguous" not in FILTER_SYSTEM
    assert "when in doubt, keep" not in system  # M7: that wording dropped 1 candidate in 80 change-runs
    [tool] = call["tools"]
    assert tool["name"] == FILTER_TOOL
    assert tool["input_schema"]["properties"]["scenarios"]["items"]["properties"]["class"]["enum"] == [
        "rerun", "untouched", "invalidated"]


def test_taking_a_candidate_out_needs_the_words_that_limit_the_change():
    callers = _transfer_callers()
    unquoted = _rows(callers, {callers[0]: ("untouched", "")})
    quoted = _rows(callers, {callers[0]: ("untouched", SCOPE)})
    client = FakeClient([_filter(unquoted), _filter(quoted)])
    im = _hybrid(client)
    correction = str(client.messages.calls[1]["messages"][-1]["content"])
    assert f"{callers[0]}: ''" in correction and "verbatim" in correction
    assert next(s for s in im.scenarios if s.id == callers[0]).label == "untouched"


def test_the_model_mode_still_drops_without_a_quote():
    """The comparison arm is unchanged: in `model` selection untouched needs no quote."""
    from ecvt.impact import CLASSIFY_TOOL

    callers = _transfer_callers()
    client = FakeClient([FakeToolUse(name=CLASSIFY_TOOL, input={"scenarios": _rows(callers, {
        c: ("untouched", "") for c in callers})})])  # fmt: skip
    im = map_impact(ingest_change(CHANGES / "c1-idempotency-key"), _graph(), SCENARIOS, client=client)
    assert im.mode == "rules+model" and im.ids("rerun") == []
    assert str(client.messages.calls[0]["system"]).count("ambiguous") >= 1 and CLASSIFY_SYSTEM != FILTER_SYSTEM


def test_a_failed_filter_keeps_every_candidate():
    callers = _transfer_callers()
    client = FakeClient([_filter(_rows(callers[1:]))] * 3)  # never valid
    im = _hybrid(client)
    assert im.model_error.startswith(f"{FILTER_TOOL}:") and im.ids("rerun") == callers


def test_ecvt_impact_takes_selection_hybrid(tmp_path, monkeypatch):
    monkeypatch.chdir(ROOT)
    out = tmp_path / "impact.json"
    argv = ["impact", "--change", str(CHANGES / "c1-idempotency-key"), "--scenarios", str(FROZEN),
            "--no-model", "--selection", "hybrid", "-o", str(out)]  # fmt: skip
    assert main(argv) == 0  # without a model there is nothing to filter
    assert '"mode": "rules-only"' in out.read_text()


def test_the_benchmark_has_a_paid_hybrid_arm(monkeypatch):
    spec = importlib.util.spec_from_file_location("change_benchmark", ROOT / "scripts" / "change_benchmark.py")
    cb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cb)
    assert cb.ARMS.index("walk") < cb.ARMS.index("hybrid") < cb.ARMS.index("ecvt")
    assert cb.ARM_RUNNERS["hybrid"] is cb.arm_hybrid
    monkeypatch.setenv("ECVT_ALLOW_MEASUREMENT", "0")
    with pytest.raises(SpendDisabled, match="hybrid arm"):
        cb.run_arm("hybrid", runs=1)


def test_the_candidate_pool_is_derived_from_hybrids_own_runs(tmp_path, monkeypatch):
    """M7: the walk arm maps without the link step, so it is no control for hybrid. The
    pool (every candidate the filter saw, kept) is read from hybrid's impact.json, $0."""
    import json

    spec = importlib.util.spec_from_file_location("change_benchmark", ROOT / "scripts" / "change_benchmark.py")
    cb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cb)
    monkeypatch.setattr(cb, "OUT", tmp_path)
    callers = _transfer_callers()
    im = _hybrid(FakeClient([_filter(_rows(callers, {callers[0]: ("untouched", SCOPE)}))]))
    run = tmp_path / "hybrid" / "run-01" / "c1-idempotency-key"
    run.mkdir(parents=True)
    im.write(run / "impact.json")
    (run / "answer.json").write_text(json.dumps({"ok": True, "cost_usd": 0.01, "new": [],
                                                 **{k: im.ids(k) for k in ("invalidated", "rerun", "ambiguous")}}))  # fmt: skip
    assert cb.derive_pool() == 1
    pool = json.loads((tmp_path / "candidates" / "run-01" / "c1-idempotency-key" / "answer.json").read_text())
    assert callers[0] not in im.ids("rerun") and callers[0] in pool["rerun"]
    assert set(im.ids("rerun")) < set(pool["rerun"]) and pool["derived_from"] == "hybrid"


def test_the_private_replay_hybrid_needs_the_model(tmp_path, capsys):
    from tests.test_private_replay import replay

    with pytest.raises(SystemExit):
        replay.main([str(tmp_path / "m.yaml"), "--hybrid"])
    assert "--hybrid filters with the model" in capsys.readouterr().err
