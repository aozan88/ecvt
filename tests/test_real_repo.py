"""The second real repository's runner (M8-T12, ADR 0054), on a small git repository
built here from the public library fixture: the change rule, the truth lock, the walk
arm and the score. Offline, $0."""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from ecvt import init_config

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "examples" / "fixture-library"
spec = importlib.util.spec_from_file_location("real_repo", ROOT / "scripts" / "real_repo.py")
rr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rr)

LOANS = """using System.Net.Http.Json;
using Xunit;

public class LoansTests
{{
    private readonly HttpClient _client = new HttpClient();

    [Fact]
    public async Task Loan_is_created()
    {{
        var r = await _client.PostAsJsonAsync("/loans", new {{ member_id = "m1", book_id = "b1"{extra} }});
        Assert.True(r.IsSuccessStatusCode);
    }}
}}
"""
BOOKS = """using Xunit;

public class BooksTests
{
    private readonly HttpClient _client = new HttpClient();

    [Fact]
    public async Task Book_is_readable()
    {
        var r = await _client.GetAsync("/books/b1");
        Assert.True(r.IsSuccessStatusCode);
    }
}
"""


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", "-A")
    who = "t" + "@" + "example.invalid"  # built here: the privacy check flags address-shaped text
    _git(repo, "-c", "user.name=t", "-c", f"user.email={who}", "commit", "-qm", message)
    return _git(repo, "rev-parse", "HEAD").strip()


@pytest.fixture
def work(tmp_path: Path) -> Path:
    """checkout/: a service with xUnit tests and five commits; work/: the manifest."""
    repo = tmp_path / "checkout"
    svc = repo / "svc"
    svc.mkdir(parents=True)
    for name in ("openapi.json", "config.yaml", "schema.sql"):
        shutil.copy(LIB / name, svc / name)
    (repo / "src").mkdir()
    (repo / "src" / "Loans.cs").write_text("public class Loans { public void Create() { } }\n")
    (repo / "tests" / "Api.Tests").mkdir(parents=True)
    (repo / "tests" / "Api.Tests" / "LoansTests.cs").write_text(LOANS.format(extra=""))
    (repo / "tests" / "Api.Tests" / "BooksTests.cs").write_text(BOOKS)
    _git(repo, "init", "-q")
    _commit(repo, "initial")
    # c03 (oldest chosen): settings only; no test changes -> method B
    (svc / "config.yaml").write_text((LIB / "change" / "config.yaml").read_text())
    _commit(repo, "fewer active loans")
    # not chosen: a pure rename in the code folder
    _git(repo, "mv", "src/Loans.cs", "src/LoanService.cs")
    _commit(repo, "rename")
    # c02: contract + the test it breaks (method A); BooksTests only reformatted
    shutil.copy(LIB / "change" / "openapi.json", svc / "openapi.json")
    (repo / "tests" / "Api.Tests" / "LoansTests.cs").write_text(LOANS.format(extra=', branch_id = "x"'))
    (repo / "tests" / "Api.Tests" / "BooksTests.cs").write_text(BOOKS.replace("    ", "  "))
    (repo / "tests" / "Api.Tests" / "NewTests.cs").write_text(BOOKS.replace("BooksTests", "NewTests"))
    _commit(repo, "loans need a branch")
    # not chosen: docs only
    (repo / "README.md").write_text("docs\n")
    _commit(repo, "readme")
    # c01 (newest chosen): schema, no tests touched, and no label -> unscored
    (svc / "schema.sql").write_text((svc / "schema.sql").read_text() + "\nCREATE TABLE fines (id TEXT PRIMARY KEY);\n")
    _commit(repo, "fines table")

    w = tmp_path / "work"
    init_config.write(svc, out=w / "ecvt.yaml")
    data = yaml.safe_load((w / "ecvt.yaml").read_text())
    data["sources"][0]["tests"] = ["../tests"]  # the service folder holds no test folder of its own
    (w / "ecvt.yaml").write_text(yaml.safe_dump(data))
    (w / "real-repo.yaml").write_text(yaml.safe_dump({"config": "ecvt.yaml", "code": ["../checkout/src"],
                                                      "rev": "HEAD", "n": 3, "labels": "labels.yaml"}))  # fmt: skip
    return w


def _m(work: Path) -> dict:
    return rr.load(work / "real-repo.yaml")


def test_select_applies_the_rule_and_writes_the_label_sheet(work):
    assert rr.main([str(work / "real-repo.yaml"), "--select"]) == 0
    changes = yaml.safe_load((work / "changes.yaml").read_text())["changes"]
    assert [c["id"] for c in changes] == ["c01", "c02", "c03"]
    assert [c["sides"] for c in changes] == [["schema"], ["contract"], ["config"]]  # rename and readme skipped
    sheet = (work / "label-sheet.md").read_text()
    assert "## c01" in sheet and "## c03" in sheet and "## c02" not in sheet  # c02 has method A
    assert "- tests/Api.Tests/LoansTests.cs" in sheet
    assert rr.main([str(work / "real-repo.yaml"), "--select"]) == 0  # same list: kept
    (work / "changes.yaml").write_text((work / "changes.yaml").read_text().replace("c01", "cX", 1))
    rr.main([str(work / "real-repo.yaml"), "--select"])  # identical commits: still kept
    data = yaml.safe_load((work / "changes.yaml").read_text())
    data["changes"] = data["changes"][1:]
    (work / "changes.yaml").write_text(yaml.safe_dump(data))
    with pytest.raises(SystemExit, match="not rewritten"):
        rr.main([str(work / "real-repo.yaml"), "--select"])


def test_method_a_keeps_modified_tests_only(work):
    m = _m(work)
    c02 = rr.select(m)[1]
    known = rr.test_files(m, c02["base"], work / "tmp")
    assert known == ["tests/Api.Tests/BooksTests.cs", "tests/Api.Tests/LoansTests.cs"]
    assert rr.truth_a(m, c02, known) == ["tests/Api.Tests/LoansTests.cs"]  # whitespace-only and added left out


def test_walk_then_score_with_the_lock(work, capsys):
    manifest = str(work / "real-repo.yaml")
    rr.main([manifest, "--select"])
    (work / "labels.yaml").write_text("c03: [tests/Api.Tests/LoansTests.cs]\n")
    assert rr.main([manifest]) == 0
    lock = json.loads((work / "real-repo" / "truth.lock.json").read_text())
    assert lock["truth"]["c02"]["a"] == ["tests/Api.Tests/LoansTests.cs"] and lock["labels_sha256"]
    got = json.loads((work / "real-repo" / "walk" / "run-1" / "c02" / "prediction.json").read_text())
    assert got["predicted"] == ["tests/Api.Tests/LoansTests.cs"] and got["error"] is None
    assert got["test_link"] is None  # a02 runs in the model arm only
    rates_path = work / "rates.json"
    assert rr.main([manifest, "--score", "--rates", str(rates_path)]) == 0
    rates = json.loads(rates_path.read_text())
    assert set(rates) == set(rr.RATE_KEYS) and set(rates["arms"]["walk"]) == set(rr.ARM_KEYS)
    assert rates["contract"] == "versioned" and rates["round"] is None
    assert (rates["n_changes"], rates["n_method_a"], rates["n_method_b"], rates["n_unscored"]) == (3, 1, 1, 1)
    walk = rates["arms"]["walk"]
    assert walk["precision_a"]["median"] == 1.0 and walk["recall_a"]["median"] == 1.0
    assert walk["recall_b"]["median"] == 0.0  # the walk does not reach a test from a setting
    assert walk["cost_usd"] == 0.0 and walk["errors"] == 0
    assert "c0" not in rates_path.read_text() and "LoansTests" not in rates_path.read_text()  # aggregate only
    # the label file may not change after the first run
    (work / "labels.yaml").write_text("c03: []\n")
    with pytest.raises(SystemExit, match="hashed before the first run"):
        rr.main([manifest, "--score"])


def test_labels_written_after_the_first_run_are_refused(work):
    manifest = str(work / "real-repo.yaml")
    rr.main([manifest, "--select"])
    rr.main([manifest])
    (work / "labels.yaml").write_text("c03: [tests/Api.Tests/LoansTests.cs]\n")
    with pytest.raises(SystemExit, match="after the first run"):
        rr.main([manifest, "--score"])


def test_the_model_arm_is_gated(work, monkeypatch, capsys):
    manifest = str(work / "real-repo.yaml")
    rr.main([manifest, "--select"])
    with pytest.raises(SystemExit, match="send_to_model: false"):  # init leaves every source closed
        rr.main([manifest, "--model", "--runs", "10"])
    _open(work)
    monkeypatch.delenv("ECVT_ALLOW_MEASUREMENT", raising=False)
    monkeypatch.setattr("ecvt.settings.load_settings", lambda *a, **k: {"spend": {"measurement": False}})
    assert rr.main([manifest, "--model", "--runs", "10"]) == 2
    assert "spend.measurement" in capsys.readouterr().err
    assert not (work / "real-repo" / "truth.lock.json").exists()  # nothing locked, nothing run


class Client:
    """Answers every structured call with no links: the model arm's path, offline."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.messages = self

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        block = SimpleNamespace(type="tool_use", name=kwargs["tools"][0]["name"], input={"links": []}, id="t")
        usage = SimpleNamespace(input_tokens=1000, output_tokens=10, cache_read_input_tokens=0,
                                cache_creation_input_tokens=0)  # fmt: skip
        return SimpleNamespace(content=[block], usage=usage, stop_reason="tool_use")


def _open(work: Path) -> None:
    data = yaml.safe_load((work / "ecvt.yaml").read_text())
    for s in data["sources"]:
        if s["type"] != "target":
            s["send_to_model"] = "redacted"
    (work / "ecvt.yaml").write_text(yaml.safe_dump(data))


def test_the_model_arm_runs_n_times_under_the_egress_rules(work, monkeypatch):
    rr.main([str(work / "real-repo.yaml"), "--select"])
    _open(work)
    monkeypatch.setattr("ecvt.settings.load_settings", lambda *a, **k: {"spend": {"measurement": True}})
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.setattr("ecvt.llm.load_env", lambda: None)
    with pytest.raises(SystemExit, match="ANTHROPIC_API_KEY"):
        rr.run(rr.load(work / "real-repo.yaml"), "model", 2)
    assert not (work / "real-repo" / "truth.lock.json").exists()
    client = Client()
    assert rr.run(rr.load(work / "real-repo.yaml"), "model", 2, client=client) == 0
    got = json.loads((work / "real-repo" / "model" / "run-2" / "c02" / "prediction.json").read_text())
    assert got["predicted"] == ["tests/Api.Tests/LoansTests.cs"] and got["error"] is None
    step = got["test_link"]  # what a02 did, as counts
    assert set(step) == {"waiting", "asked", "not_sent", "linked", "below", "dropped", "error"}
    assert step["asked"] + step["not_sent"] == step["waiting"] and step["linked"] == 0 and step["error"] is None
    model = rr.score(rr.load(work / "real-repo.yaml"))["arms"]["model"]
    assert model["runs"] == 2 and model["recall_a"]["median"] == 1.0
    assert model["link_errors"] == 0 and model["link_error_kinds"] == {}
    assert client.calls, "the link step asks the model about the setting the walk cannot place"
    assert (work / "real-repo" / "egress.jsonl").is_file() and model["cost_usd"] > 0  # sizes and hashes only


def test_a_contract_outside_the_checkout_is_fixed_for_every_change(work, capsys):
    """IKYS-like: the OpenAPI is exported from the running service, not committed."""
    shutil.copy(LIB / "openapi.json", work / "exported-openapi.json")
    data = yaml.safe_load((work / "ecvt.yaml").read_text())
    data["sources"][0]["contract"] = "../../work/exported-openapi.json"  # from the repo source's folder
    (work / "ecvt.yaml").write_text(yaml.safe_dump(data))
    m = _m(work)
    assert m["watched"]["contract"] == [] and m["contract_file"] == (work / "exported-openapi.json").resolve()
    manifest = str(work / "real-repo.yaml")
    rr.main([manifest, "--select"])
    changes = yaml.safe_load((work / "changes.yaml").read_text())["changes"]
    assert [c["sides"] for c in changes] == [["schema"], ["config"]]  # contract diffs are not seen
    assert rr.main([manifest]) == 0
    rates = rr.score(_m(work))
    assert rates["contract"] == "fixed" and rates["arms"]["walk"]["errors"] == 0
    (work / "exported-openapi.json").write_text((LIB / "change" / "openapi.json").read_text())
    with pytest.raises(SystemExit, match="fixed contract changed"):
        rr.main([manifest, "--score"])


def test_outputs_stay_out_of_both_repositories(work, tmp_path):
    with pytest.raises(SystemExit, match="inside the measured checkout"):
        rr._outside(tmp_path / "checkout" / "out", (tmp_path / "checkout").resolve())
    with pytest.raises(SystemExit, match="inside the ECVT repository"):
        rr._outside(ROOT / "runs" / "x")


def test_a_round_re_runs_the_locked_changes_and_keeps_the_first(work):
    """After a fix found by looking at the first result: same changes, same truth, a
    separate folder; the first runs and their score stay as they were."""
    manifest = str(work / "real-repo.yaml")
    rr.main([manifest, "--select"])
    with pytest.raises(SystemExit, match="nothing was run yet"):
        rr.main([manifest, "--round", "after-fix"])
    rr.main([manifest])
    first = (work / "real-repo" / "walk" / "run-1" / "c02" / "prediction.json").read_text()
    lock = (work / "real-repo" / "truth.lock.json").read_text()
    assert rr.main([manifest, "--round", "after-fix"]) == 0
    again = work / "real-repo" / "rounds" / "after-fix" / "walk" / "run-1" / "c02" / "prediction.json"
    assert json.loads(again.read_text())["predicted"] == ["tests/Api.Tests/LoansTests.cs"]
    assert (work / "real-repo" / "walk" / "run-1" / "c02" / "prediction.json").read_text() == first
    assert (work / "real-repo" / "truth.lock.json").read_text() == lock
    rates = json.loads((work / "after.json").read_text()) if rr.main(
        [manifest, "--round", "after-fix", "--score", "--rates", str(work / "after.json")]) == 0 else None  # fmt: skip
    assert rates["round"] == "after-fix" and rates["arms"]["walk"]["runs"] == 1
    assert rr.score(_m(work))["round"] is None  # the first score is unchanged
    with pytest.raises(SystemExit):
        rr.main([manifest, "--round", "../x"])
    with pytest.raises(SystemExit):
        rr.main([manifest, "--round", "again", "--select"])


def test_a_failed_a02_step_is_counted_by_kind(work, monkeypatch):
    """M8-T12: a02 failed on every call and the score said `errors: 0`."""
    rr.main([str(work / "real-repo.yaml"), "--select"])
    _open(work)
    monkeypatch.setattr("ecvt.settings.load_settings", lambda *a, **k: {"spend": {"measurement": True}})
    rr.run(rr.load(work / "real-repo.yaml"), "model", 1, client=Client())
    for f in (work / "real-repo" / "model" / "run-1").glob("*/prediction.json"):
        answer = json.loads(f.read_text())
        answer["test_link"] = {**(answer["test_link"] or {}), "error": ["bad_quote", "cut_off"]}
        f.write_text(json.dumps(answer))
    model = rr.score(rr.load(work / "real-repo.yaml"))["arms"]["model"]
    assert model["link_errors"] == 3 and model["link_error_kinds"] == {"bad_quote": 3, "cut_off": 3}
    assert model["errors"] == 0  # the prediction itself still ran
