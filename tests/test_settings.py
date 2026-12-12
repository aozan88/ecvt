"""Spend settings (ADR 0031): nothing that costs the owner money starts unless a
setting allows it — the page's runs, the measurement scripts — and how many runs a
measurement makes is a setting, not code."""

import importlib.util
import threading
from pathlib import Path

import pytest
import yaml

from ecvt import trigger_server as ts
from ecvt.settings import (
    DEFAULTS,
    SpendDisabled,
    load_settings,
    measurement,
    require_spend,
    spend_allowed,
)
from tests.test_trigger_server import _call

ROOT = Path(__file__).resolve().parents[1]


def test_committed_file_mirrors_the_defaults_and_spends_nothing():
    committed = yaml.safe_load((ROOT / "ecvt-settings.yaml").read_text(encoding="utf-8"))
    assert committed == DEFAULTS
    assert committed["spend"] == {"page_runs": False, "measurement": False}
    assert committed["measurement"]["injection"]["opus_runs"] == 2


def test_local_file_and_environment_override(tmp_path):
    (tmp_path / "ecvt-settings.yaml").write_text(yaml.safe_dump(DEFAULTS), encoding="utf-8")
    (tmp_path / "ecvt-settings.local.yaml").write_text(
        "spend: {measurement: true}\nmeasurement: {injection: {opus_runs: 3}}\n", encoding="utf-8"
    )
    s = load_settings(tmp_path, environ={})
    assert s["spend"] == {"page_runs": False, "measurement": True}
    assert s["measurement"]["injection"] == {"ecvt_runs": 10, "opus_runs": 3}
    s = load_settings(
        tmp_path, environ={"ECVT_ALLOW_MEASUREMENT": "0", "ECVT_ALLOW_PAGE_RUNS": "true"}
    )
    assert s["spend"] == {"page_runs": True, "measurement": False}


@pytest.mark.parametrize(
    "text", ["spend: {page_run: true}\n", "measurement: {chnage: {runs: 1}}\n"]
)
def test_a_misspelt_setting_is_refused_not_ignored(tmp_path, text):
    (tmp_path / "ecvt-settings.local.yaml").write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="unknown setting"):
        load_settings(tmp_path, environ={})


def test_the_retired_router_section_is_read_and_ignored(tmp_path):
    """ADR 0053 removed the open-case check and its cap; an older local file still loads."""
    (tmp_path / "ecvt-settings.local.yaml").write_text("router: {max_usd: 0.01}\n", encoding="utf-8")
    assert "router" not in load_settings(tmp_path, environ={})


def test_a_bad_flag_is_refused(tmp_path):
    with pytest.raises(ValueError, match="true or false"):
        load_settings(tmp_path, environ={"ECVT_ALLOW_MEASUREMENT": "maybe"})


def test_require_spend_says_how_to_turn_it_on(monkeypatch):
    monkeypatch.setenv("ECVT_ALLOW_MEASUREMENT", "0")
    with pytest.raises(SpendDisabled, match="ECVT_ALLOW_MEASUREMENT=1"):
        require_spend("measurement", "x")
    monkeypatch.setenv("ECVT_ALLOW_MEASUREMENT", "1")
    require_spend("measurement", "x")
    assert spend_allowed("measurement") and measurement("change", "runs") == 10


# ------------------------------------------------------------------ the page


@pytest.fixture
def read_only(tmp_path, monkeypatch):
    monkeypatch.setenv("ECVT_ALLOW_PAGE_RUNS", "0")
    calls = []
    config = ts.TriggerConfig(token="s3cret", out_root=tmp_path)
    httpd = ts.build_server(
        "127.0.0.1", 0, config, lambda *a: calls.append(a) or {"status": "completed"}
    )
    threading.Thread(target=httpd.serve_forever, args=(0.05,), daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", calls, monkeypatch
    httpd.shutdown()
    httpd.server_close()


def test_a_read_only_server_starts_no_run(read_only):
    url, calls, monkeypatch = read_only
    assert _call(f"{url}/health")[1]["runs"] is False
    for path in ("/runs", "/runs?wait=true"):
        status, body = _call(f"{url}{path}", {"target": "examples/wallet-api", "plugin": "wallet"})
        assert status == 403 and "spend.page_runs" in body["error"]
    assert calls == [] and _call(f"{url}/runs")[0] == 200  # history stays readable
    monkeypatch.setenv("ECVT_ALLOW_PAGE_RUNS", "1")  # read per request: no restart
    assert _call(f"{url}/health")[1]["runs"] is True


def test_the_page_disables_run_when_the_server_is_read_only():
    page = (ROOT / "ecvt" / "ui.html").read_text(encoding="utf-8")
    assert "h.runs !== false" in page and "Runs are off on this server" in page


# ------------------------------------------------------------------ measurement scripts


def _script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("argv", [["--arm", "ecvt"], ["--arm", "opus", "--inject", "claim"]])
def test_paid_arms_do_not_run_when_measurement_is_off(argv, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("ECVT_ALLOW_MEASUREMENT", "0")
    cb = _script("change_benchmark")
    monkeypatch.setattr(cb, "OUT", tmp_path)
    monkeypatch.setattr(cb, "ARM_RUNNERS", {k: pytest.fail for k in cb.ARM_RUNNERS})
    assert cb.main(argv) == 2
    assert "spend.measurement is off" in capsys.readouterr().err and not any(tmp_path.iterdir())


def test_walk_arm_is_free_and_runs_anyway(monkeypatch, tmp_path):
    monkeypatch.setenv("ECVT_ALLOW_MEASUREMENT", "0")
    cb = _script("change_benchmark")
    monkeypatch.setattr(cb, "OUT", tmp_path)
    assert (
        cb.run_arm("walk", 1) == 0.0 and len(list(tmp_path.glob("walk/run-01/*/answer.json"))) == 5
    )


def test_run_counts_come_from_the_settings(monkeypatch):
    cb = _script("change_benchmark")
    assert cb.default_runs("opus", "claim") == 2 and cb.default_runs("ecvt", "claim") == 10
    assert cb.default_runs("opus") == 10 and cb.default_runs("walk", "claim") == 10


def test_an_invocation_stops_at_its_ceiling(monkeypatch, tmp_path):
    monkeypatch.setenv("ECVT_ALLOW_MEASUREMENT", "1")
    cb = _script("change_benchmark")
    monkeypatch.setattr(cb, "OUT", tmp_path)
    monkeypatch.setattr(cb, "measurement", lambda *k: {("max_usd",): 2.5}.get(k, 1))
    seen = []

    def costly(cid, out, **_):
        seen.append(cid)
        return {
            "ok": True,
            "cost_usd": 1.0,
            "invalidated": [],
            "rerun": [],
            "ambiguous": [],
            "new": [],
        }

    monkeypatch.setattr(cb, "ARM_RUNNERS", {"ecvt": costly})
    assert cb.run_arm("ecvt", 2) == 3.0 and len(seen) == 3


@pytest.mark.parametrize(("name", "argv"), [
    ("route_benchmark", ["--label", "x", "--runs", "1"]),
    ("baseline", ["--arm", "ecvt"]),
    ("n_run", ["--label", "x", "--runs", "1"]),
    ("measure_a03", ["--label", "x", "--runs", "1"]),
])  # fmt: skip
def test_every_measurement_script_is_gated(name, argv, monkeypatch, capsys):
    monkeypatch.setenv("ECVT_ALLOW_MEASUREMENT", "0")
    assert _script(name).main(argv) == 2
    assert "spend.measurement is off" in capsys.readouterr().err


def test_live_evals_are_gated_and_free_ones_are_not(monkeypatch, capsys):
    from ecvt import evals

    monkeypatch.setenv("ECVT_ALLOW_MEASUREMENT", "0")
    dataset = str(ROOT / "agents" / "a01_manager" / "eval_dataset.jsonl")
    assert evals.main([dataset]) == 2
    assert "spend.measurement is off" in capsys.readouterr().err
    assert evals.main([dataset, "--check-only"]) == 0
