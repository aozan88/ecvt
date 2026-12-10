"""a09 time-ordered on a private system (M7-T2, ADR 0044). The system is the made-up
payroll service of tests/fixtures/csharp, given a dated history here: five changes to
one calculation step, each followed by the fix that undid it. The older three are
train, the newer two test. A model run is stood in for by the walk's answer with the
reached scenarios turned into the model's `untouched`, the miss a hint exists for."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures" / "csharp"
ROOT = Path(__file__).resolve().parents[1]

spec = importlib.util.spec_from_file_location("private_replay", ROOT / "scripts" / "private_replay.py")
replay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(replay)

ALLOWED = {"n_train", "n_test", "runs", "off", "on", "hint_precision", "cost_usd"}


def _git(repo: Path, *args: str, date: str | None = None) -> str:
    env = {**os.environ, **({"GIT_COMMITTER_DATE": date, "GIT_AUTHOR_DATE": date} if date else {})}
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
                           *args], capture_output=True, text=True, check=True, env=env).stdout.strip()  # fmt: skip


def _flip(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))


def _dated(day: int) -> str:
    return f"2025-01-{day:02d}T12:00:00+00:00"


@pytest.fixture(scope="module")
def history(tmp_path_factory) -> dict:
    """base, then five times: a change to the SSI ceiling and its fix the day after. The
    third change has a second fix, dated after both test changes (not yet known then)."""
    repo = tmp_path_factory.mktemp("system")
    _git(repo, "init", "-q")
    shutil.copytree(FIX / "src", repo / "src")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base", date=_dated(1))
    bll = repo / "src" / "BLL" / "PayrollBLL.cs"

    def commit(message: str, day: int) -> str:
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", message, date=_dated(day))
        return _git(repo, "rev-parse", "HEAD")

    changes = []
    for n, day in enumerate((2, 4, 6, 8, 10), start=1):
        _flip(bll, "var ceiling = 7.5m * MinWage();", "var ceiling = 8m * MinWage();")
        change = {"id": f"c{n}", "commit": commit(f"change {n}", day)}
        _flip(bll, "var ceiling = 8m * MinWage();", "var ceiling = 7.5m * MinWage();")
        change["fixes"] = [commit(f"fix {n}", day + 1)]
        if n == 3:
            _flip(bll, "var ceiling = 7.5m * MinWage();", "var ceiling = 7.5m * MinWage(); // checked")
            change["late_fix"] = commit("fix 3, again", 20)
        changes.append(change)
    return {"repo": repo, "changes": changes}


def _manifest(tmp_path: Path, history: dict, truth: dict[str, list[str]], late_only: bool = False) -> Path:
    """`late_only`: c3's only fix is the one dated after the test changes."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    shutil.copy(FIX / "openapi.json", tmp_path / "openapi.json")
    shutil.copy(FIX / "scenarios.jsonl", tmp_path / "scenarios.jsonl")
    changes = []
    for c in history["changes"]:
        fixes = [c["late_fix"]] if late_only and "late_fix" in c else c["fixes"] + ([c["late_fix"]] if "late_fix" in c else [])
        changes.append({"id": c["id"], "commit": c["commit"], "fixes": fixes, "truth": truth.get(c["id"], [])})
    data = {"repo": str(history["repo"]), "contract": "openapi.json", "code": ["src"],
            "scenarios": "scenarios.jsonl", "changes": changes}  # fmt: skip
    path = tmp_path / "manifest.yaml"
    path.write_text(json.dumps(data))
    return path


@pytest.fixture(scope="module")
def model_run(history, tmp_path_factory) -> Path:
    """The walk's replay, the test changes' reached scenarios turned into model misses."""
    tmp = tmp_path_factory.mktemp("run")
    manifest = _manifest(tmp, history, truth={})
    out = tmp / "replay"
    assert replay.main([str(manifest), "--out", str(out)]) == 0
    for cid in ("c4", "c5"):
        path = out / "run-1" / cid / "impact.json"
        impact = json.loads(path.read_text())
        for entry in impact["scenarios"]:
            if entry["label"] == "rerun":
                entry.update(label="untouched", decided_by="model", reason="nothing in the document")
        path.write_text(json.dumps(impact))
    return out


TRUTH = {"c4": ["sc-calc"], "c5": ["sc-calc"]}


def _knowledge(tmp_path: Path, history: dict, run: Path, truth: dict, late_only: bool = False) -> tuple[dict, Path]:
    manifest = _manifest(tmp_path, history, truth, late_only)
    rates = tmp_path / "k.json"
    out = tmp_path / "knowledge"
    assert replay.main([str(manifest), "--knowledge", str(run), "--out", str(out), "--rates", str(rates)]) == 0
    return json.loads(rates.read_text()), out


def test_the_split_is_by_commit_date_older_half_train(history, tmp_path):
    m = replay.load_manifest(_manifest(tmp_path, history, TRUTH))
    m["changes"] = list(reversed(m["changes"]))  # manifest order does not matter
    train, test = replay.time_split(m)
    assert [c["id"] for c in train] == ["c1", "c2", "c3"]
    assert [c["id"] for c in test] == ["c4", "c5"]


def test_a_hint_raises_a_model_miss_from_older_changes_fixes(history, model_run, tmp_path):
    result, out = _knowledge(tmp_path, history, model_run, TRUTH)
    assert (result["n_train"], result["n_test"], result["runs"], result["cost_usd"]) == (3, 2, 1, 0.0)
    assert result["off"]["recall"] is None or result["off"]["recall"]["median"] == 0.0
    assert result["on"]["recall"]["median"] == 1.0
    assert result["hint_precision"] == 1.0
    impact = json.loads((out / "run-1" / "c5" / "impact.json").read_text())
    hinted = [e for e in impact["scenarios"] if e["decided_by"] == "hint"]
    assert [e["id"] for e in hinted] == ["sc-calc"] and hinted[0]["label"] == "rerun"


def test_nothing_is_learned_from_later_changes_or_fixes_not_yet_made(history, model_run, tmp_path):
    _, out = _knowledge(tmp_path / "timely", history, model_run, TRUTH)
    k5 = json.loads((out / "run-1" / "c5" / "knowledge.json").read_text())
    assert k5["sources"] == ["c1", "c2", "c3"]  # never a test change, never one made later
    assert {c for by_change in k5["signatures"].values() for c in by_change} == {"c1", "c2", "c3"}
    # c3's only fix dated after both test changes: at their time c3's outcome is unknown
    late, out = _knowledge(tmp_path / "late", history, model_run, TRUTH, late_only=True)
    for cid in ("c4", "c5"):
        assert json.loads((out / "run-1" / cid / "knowledge.json").read_text())["sources"] == ["c1", "c2"]
    assert late["on"]["hinted_per_run"]["max"] == 0.0  # two changes are below the threshold


def test_a_late_fix_counts_once_its_date_has_passed(history, model_run, tmp_path):
    m = replay.load_manifest(_manifest(tmp_path, history, TRUTH, late_only=True))
    blind = {**m, "changes": [replay.without_truth(c) for c in m["changes"]]}
    train, test = replay.time_split(blind)
    late = replay.commit_time(m["repo"], train[2]["fixes"][0])
    assert late > replay.commit_time(m["repo"], test[-1]["commit"])
    assert replay.learn_before(blind, train, late, model_run / "run-1", tmp_path, {}).sources == ["c1", "c2"]
    assert replay.learn_before(blind, train, late + 1, model_run / "run-1", tmp_path, {}).sources == [
        "c1", "c2", "c3"]  # fmt: skip


def test_the_truth_is_never_read_by_learning(history, model_run, tmp_path):
    a, out_a = _knowledge(tmp_path / "a", history, model_run, TRUTH)
    wrong = {**TRUTH, "c1": ["sc-get"], "c2": [], "c3": ["sc-get", "sc-calc"]}
    b, out_b = _knowledge(tmp_path / "b", history, model_run, wrong)
    assert a == b  # train labels changed nothing
    for cid in ("c4", "c5"):
        assert (out_a / "run-1" / cid / "knowledge.json").read_text() == (
            out_b / "run-1" / cid / "knowledge.json"
        ).read_text()
    m = replay.load_manifest(_manifest(tmp_path / "a", history, TRUTH))
    with pytest.raises(AssertionError, match="never reads the truth"):
        replay.learn_before(m, m["changes"][:3], 10**10, model_run / "run-1", tmp_path, {})


def test_only_aggregate_fields_leave_and_never_into_this_repository(history, model_run, tmp_path):
    result, out = _knowledge(tmp_path, history, model_run, TRUTH)
    assert set(result) == ALLOWED == set(replay.KNOWLEDGE_KEYS)
    assert json.loads((out / "knowledge-rates.json").read_text()) == result
    manifest = _manifest(tmp_path, history, TRUTH)
    with pytest.raises(SystemExit, match="replay results stay outside"):
        replay.main([str(manifest), "--knowledge", str(model_run), "--out", str(tmp_path / "k"),
                     "--rates", str(ROOT / "artifacts" / "k.json")])  # fmt: skip


def test_knowledge_reads_a_model_run_and_spends_nothing(history, tmp_path):
    manifest = _manifest(tmp_path, history, TRUTH)
    with pytest.raises(SystemExit):
        replay.main([str(manifest), "--knowledge", str(tmp_path), "--model"])
    with pytest.raises(SystemExit, match="no run has every test change"):
        replay.main([str(manifest), "--knowledge", str(tmp_path / "empty"), "--out", str(tmp_path / "k")])
