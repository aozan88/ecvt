"""A code commit as a change record, and the private replay (M6-T4, ADR 0040). The
system is the made-up payroll service of tests/fixtures/csharp, given a git history
here: a base, a change to one calculation step, and the fix that came after."""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from ecvt.code_changes import changed_methods, code_record, file_diffs

FIX = Path(__file__).parent / "fixtures" / "csharp"
ROOT = Path(__file__).resolve().parents[1]
BLL = "code:Demo.BLL.PayrollBLL"

spec = importlib.util.spec_from_file_location(
    "private_replay", ROOT / "scripts" / "private_replay.py"
)
replay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(replay)


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
                           *args], capture_output=True, text=True, check=True).stdout.strip()  # fmt: skip


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))


@pytest.fixture(scope="module")
def history(tmp_path_factory) -> dict:
    """base → change (the SSI ceiling and a new helper) → fix (the ceiling again)."""
    repo = tmp_path_factory.mktemp("system")
    _git(repo, "init", "-q")
    shutil.copytree(FIX / "src", repo / "src")
    first = _commit(repo, "base")
    bll = repo / "src" / "BLL" / "PayrollBLL.cs"
    _edit(
        bll,
        "var ceiling = 7.5m * MinWage();",
        "var ceiling = 8m * MinWage();\n\n            Log(ceiling);",
    )
    _edit(
        bll,
        "        public decimal Unused",
        "        private void Log(decimal x) { }\n\n        public decimal Unused",
    )
    _edit(
        bll,
        "    public interface IPayrollBLL\n    {",
        "    public interface IPayrollBLL\n    {\n        int Version { get; }",
    )
    change = _commit(repo, "Payroll - SSI ceiling follows the new rate")
    _edit(bll, "var ceiling = 8m * MinWage();", "var ceiling = 7.5m * MinWage();")
    fix = _commit(repo, "Payroll - SSI ceiling fix")
    return {"repo": repo, "base": first, "change": change, "fix": fix}


def test_a_diff_reads_as_removed_and_added_lines_per_file():
    diff = ("diff --git a/x.cs b/x.cs\n--- a/x.cs\n+++ b/x.cs\n@@ -3,2 +3,3 @@\n-old\n+new\n+more\n"
            "diff --git a/y.cs b/y.cs\nnew file mode 100644\n--- /dev/null\n+++ b/y.cs\n@@ -0,0 +1 @@\n+fresh\n")  # fmt: skip
    a, b = file_diffs(diff)
    assert (a.old, a.new, a.removed, a.added) == (
        "x.cs",
        "x.cs",
        [(3, "old")],
        [(3, "new"), (4, "more")],
    )
    assert (b.old, b.new, b.added) == (None, "y.cs", [(1, "fresh")])


def test_a_commit_changes_the_methods_its_lines_fall_in(history):
    items, outside = changed_methods(history["repo"], history["change"])
    assert [(i.element, i.change, i.kind) for i in items] == [
        (f"{BLL}.CalcSsiBase", "changed", "code"),
        (f"{BLL}.Log", "added", "code"),
    ]
    assert outside == 1  # the interface property: no method body; the blank line: nothing
    assert items[0].pointer.startswith("/src/BLL/PayrollBLL.cs/lines/")


def test_a_commit_is_a_business_rule_change_its_diff_quotable(history):
    record = code_record(history["repo"], history["change"], paths=["src"], id="ch1")
    assert (record.id, record.kind, record.diffed) == ("ch1", "business_rule", ["code"])
    assert record.title == "Payroll - SSI ceiling follows the new rate"
    assert "+ " + "            var ceiling = 8m * MinWage();" in record.document_diff.splitlines()
    assert "var ceiling = 8m * MinWage();" in record.evidence_text()  # what a model may quote
    assert "@@ src/BLL/PayrollBLL.cs @@" in record.document_diff


def _manifest(tmp_path: Path, history: dict, truth: list[str] | None) -> Path:
    shutil.copy(FIX / "openapi.json", tmp_path / "openapi.json")
    shutil.copy(FIX / "scenarios.jsonl", tmp_path / "scenarios.jsonl")
    change = {"id": "ch1", "commit": history["change"], "fixes": [history["fix"]]}
    if truth is not None:
        change["truth"] = truth
    data = {"repo": str(history["repo"]), "contract": "openapi.json", "code": ["src"],
            "scenarios": "scenarios.jsonl", "changes": [change]}  # fmt: skip
    path = tmp_path / "manifest.yaml"
    path.write_text(json.dumps(data))  # JSON is YAML
    return path


def test_the_walk_selects_what_runs_the_changed_step_and_reports_only_rates(history, tmp_path):
    manifest = _manifest(tmp_path, history, truth=["sc-calc", "sc-get"])
    rates_file = tmp_path / "rates.json"
    assert replay.main([str(manifest), "--rates", str(rates_file)]) == 0
    answer = json.loads((tmp_path / "replay" / "run-1" / "ch1" / "answer.json").read_text())
    assert answer["selected"] == ["sc-calc"] and answer["mode"] == "rules-only"
    rates = json.loads(rates_file.read_text())
    assert set(rates) == set(replay.RATE_KEYS)  # what gate G6-2 lets leave the private side
    assert rates == {"n_changes": 1, "runs": 1, "selected_precision": 1.0, "selected_recall": 0.5,
                     "catch_rate": None, "cost_usd": 0.0}  # fmt: skip


def test_an_unlabelled_change_is_replayed_but_not_scored(history, tmp_path):
    manifest = _manifest(tmp_path, history, truth=None)
    assert replay.main([str(manifest)]) == 0
    rates = json.loads((tmp_path / "replay" / "rates.json").read_text())
    assert rates["n_changes"] == 0 and rates["selected_recall"] is None


def test_suggest_walks_from_what_the_fixes_changed(history, tmp_path):
    manifest = _manifest(tmp_path, history, truth=None)
    assert replay.main([str(manifest), "--suggest"]) == 0
    import yaml

    data = yaml.safe_load((tmp_path / "replay" / "suggest.yaml").read_text())
    assert data["ch1"]["fix_methods"] == [f"{BLL}.CalcSsiBase"]
    assert data["ch1"]["suggested"] == ["sc-calc"]
    assert data["ch1"]["fixes"][0].endswith("Payroll - SSI ceiling fix")


def test_results_never_go_inside_this_repository(history, tmp_path):
    manifest = _manifest(tmp_path, history, truth=None)
    with pytest.raises(SystemExit, match="replay results stay outside"):
        replay.main([str(manifest), "--out", str(ROOT / "artifacts" / "replay")])


def test_commits_are_read_as_strings(tmp_path):
    path = tmp_path / "m.yaml"
    path.write_text("repo: .\ncontract: c.json\ncode: [src]\nscenarios: s.jsonl\n"
                    "changes:\n  - {id: a, commit: 46630823, fixes: [12e45678]}\n")  # fmt: skip
    change = replay.load_manifest(path)["changes"][0]
    assert (change["commit"], change["fixes"]) == ("46630823", ["12e45678"])


def test_the_model_run_needs_measurement_spend(history, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ECVT_ALLOW_MEASUREMENT", "0")
    manifest = _manifest(tmp_path, history, truth=None)
    assert replay.main([str(manifest), "--model"]) == 2
    assert "spend.measurement is off" in capsys.readouterr().err


def test_a_change_made_in_several_commits_reads_from_its_base(history):
    record = code_record(history["repo"], history["fix"], paths=["src"], base=history["base"])
    assert [(i.element, i.change) for i in record.items] == [(f"{BLL}.CalcSsiBase", "changed"),
                                                              (f"{BLL}.Log", "added")]  # fmt: skip
    assert "SSI ceiling fix" in record.document and "follows the new rate" in record.document


def test_a_manifest_names_services_and_each_change_its_own(history, tmp_path):
    shutil.copy(FIX / "openapi.json", tmp_path / "openapi.json")
    shutil.copy(FIX / "scenarios.jsonl", tmp_path / "scenarios.jsonl")
    svc = {"contract": "openapi.json", "code": ["src"], "scenarios": "scenarios.jsonl"}
    data = {"repo": str(history["repo"]), "services": {"payroll": svc, "other": svc},
            "changes": [{"id": "ch1", "service": "payroll", "commit": history["change"], "truth": ["sc-calc"]},
                        {"id": "ch2", "service": "other", "commit": history["fix"], "base": history["base"],
                         "truth": ["sc-calc"]}]}  # fmt: skip
    manifest = tmp_path / "manifest.yaml"
    manifest.write_text(json.dumps(data))
    assert replay.main([str(manifest)]) == 0
    rates = json.loads((tmp_path / "replay" / "rates.json").read_text())
    assert (rates["n_changes"], rates["selected_precision"], rates["selected_recall"]) == (
        2,
        1.0,
        1.0,
    )
    data["changes"][1]["service"] = "billing"
    manifest.write_text(json.dumps(data))
    with pytest.raises(SystemExit, match="ch2 names no service"):
        replay.load_manifest(manifest)
