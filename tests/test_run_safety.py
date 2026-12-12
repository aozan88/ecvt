"""M8-T4: run safety and server auth. prod sends only GET / HEAD / OPTIONS, requests
stay on allowed hosts, a rate limit holds, a kill switch stops a run; `POST /runs`
needs a token and a callback goes only to an allowed host. Offline, $0."""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest

from ecvt import run_safety
from ecvt import trigger_server as ts
from ecvt.execution import RunnerConfig, run_scenarios
from ecvt.results import ErrorType, RunOutcome, StepOutcome
from ecvt.run_safety import RunRefused, RunSafety
from tests.test_execution import scenario

BASE = "http://wallet.test"


def _config(safety: RunSafety | None) -> RunnerConfig:
    return RunnerConfig(base_url=BASE, timeout_s=5.0, max_transport_retries=0, backoff_s=0.0, safety=safety)


def _recording() -> tuple[list[httpx.Request], httpx.MockTransport]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201 if request.method == "POST" else 200, json={"id": "a1", "balance": 1})

    return seen, httpx.MockTransport(handler)


async def _run(scenarios: list[Any], safety: RunSafety | None) -> tuple[list[Any], list[httpx.Request]]:
    seen, transport = _recording()
    async with httpx.AsyncClient(transport=transport, base_url=BASE) as client:
        return await run_scenarios(scenarios, _config(safety), client), seen


def _get(path: str = "/accounts/a1/balance") -> dict[str, Any]:
    return {"name": "read", "method": "GET", "path": path}


def _yaml(root: Path, environment: str, extra: str = "") -> Path:
    (root / "ecvt.yaml").write_text(
        "version: 1\nproject: p\nsources:\n"
        f"  - {{id: api, type: target, base_url_env: P_URL, environment: {environment}{extra}}}\n",
        encoding="utf-8",
    )
    return root


# ------------------------------------------------------------------ environment


async def test_prod_sends_reads_and_refuses_writes():
    safety = RunSafety(environment="prod", base_url=BASE)
    (record,), seen = await _run([scenario(setup=[], action=_get())], safety)
    assert record.outcome is RunOutcome.COMPLETED and [r.method for r in seen] == ["GET"]

    (record,), seen = await _run([scenario()], safety)  # setup POSTs /accounts
    assert seen == [] and record.outcome is RunOutcome.SETUP_FAILED
    step = record.setup[0]
    assert step.error_type is ErrorType.REFUSED and step.outcome is StepOutcome.ERROR
    assert "only GET / HEAD / OPTIONS" in step.error and "--allow-prod-writes" in step.error


@pytest.mark.parametrize("env", ["dev", "staging"])
async def test_dev_and_staging_send_writes(env):
    (record,), seen = await _run([scenario(setup=[], action={"name": "w", "method": "POST", "path": "/accounts",
                                                             "body": {"owner": "a"}})], RunSafety(environment=env))  # fmt: skip
    assert record.outcome is RunOutcome.COMPLETED and [r.method for r in seen] == ["POST"]


async def test_a_prod_write_override_is_explicit_and_audited(tmp_path):
    safety = run_safety.build(base_url=BASE, environment="prod", allow_prod_writes="hotfix check, ticket 42",
                              out_dir=tmp_path)  # fmt: skip
    (record,), seen = await _run([scenario()], safety)
    assert record.outcome is RunOutcome.COMPLETED and "POST" in {r.method for r in seen}
    (line,) = [json.loads(x) for x in (tmp_path / "audit.jsonl").read_text().splitlines()]
    assert line["event"] == "prod_write_override" and line["reason"] == "hotfix check, ticket 42"
    with pytest.raises(ValueError, match="needs a reason"):
        run_safety.build(base_url=BASE, environment="prod", allow_prod_writes="  ", out_dir=tmp_path)


def test_the_override_means_nothing_outside_prod(tmp_path):
    safety = run_safety.build(base_url=BASE, environment="dev", allow_prod_writes="x", out_dir=tmp_path)
    assert safety.prod_writes_reason is None and not (tmp_path / "audit.jsonl").exists()


def test_environment_comes_from_ecvt_yaml_and_prod_cannot_be_loosened(tmp_path):
    _yaml(tmp_path, "prod")
    assert run_safety.build(base_url=BASE, target_dir=tmp_path).environment == "prod"
    with pytest.raises(RunRefused, match="cannot loosen"):
        run_safety.build(base_url=BASE, target_dir=tmp_path, environment="dev")
    assert run_safety.build(base_url=BASE, target_dir=_yaml(tmp_path, "dev"), environment="prod").environment == "prod"


def test_ecvt_run_refuses_a_loosened_prod_before_anything_runs(tmp_path, capsys):
    from ecvt.cli import main

    target = _yaml(tmp_path, "prod")
    (target / "openapi.json").write_text("{}")
    out = tmp_path / "out"
    assert main(["run", "--target", str(target), "--environment", "dev", "--out-dir", str(out)]) == 1
    assert "cannot loosen" in capsys.readouterr().err
    # Nothing ran: the only file is the audit, which records the refused run (M8-T7)
    assert [p.name for p in out.iterdir()] == ["audit.jsonl"]
    events = [json.loads(ln)["event"] for ln in (out / "audit.jsonl").read_text().splitlines()]
    assert events[0] == "trigger" and events[-1] == "end" and "output" not in events


# ------------------------------------------------------------------ hosts


def test_every_request_is_checked_against_the_host_list():
    safety = RunSafety(environment="dev", base_url=BASE)
    safety.check("GET", f"{BASE}/accounts")
    with pytest.raises(RunRefused, match="elsewhere.example.org is not allowed"):
        safety.check("GET", "https://elsewhere.example.org/steal")


def test_base_url_must_be_the_targets_host(tmp_path):
    target = _yaml(tmp_path, "staging", ", allowed_hosts: [auth.example.org], rate_limit_per_s: 50")
    (target / "ecvt.yaml").write_text((target / "ecvt.yaml").read_text().replace(
        "base_url_env: P_URL", "base_url: https://api.example.org"))  # fmt: skip
    with pytest.raises(RunRefused, match="evil.example.org is not the target's"):
        run_safety.build(base_url="https://evil.example.org", target_dir=target)
    safety = run_safety.build(base_url="https://auth.example.org", target_dir=target)
    assert safety.allowed_hosts == {"api.example.org", "auth.example.org"} and safety.rate_per_s == 50


def test_the_target_host_may_come_from_its_env_and_loopback_is_one_machine(tmp_path, monkeypatch):
    target = _yaml(tmp_path, "dev")
    monkeypatch.setenv("P_URL", "http://127.0.0.1:8000")
    assert "localhost" in run_safety.build(base_url="http://localhost:8000", target_dir=target).allowed_hosts
    with pytest.raises(RunRefused):
        run_safety.build(base_url="http://other.example.org:8000", target_dir=target)


def test_the_wallet_example_runs_on_its_default_base_url():
    from ecvt.execution import DEFAULT_BASE_URL

    safety = run_safety.build(base_url=DEFAULT_BASE_URL, target_dir=Path(__file__).resolve().parents[1] / "examples" / "wallet-api")
    assert safety.environment == "dev" and safety.methods is None


def test_a_bad_rate_limit_in_ecvt_yaml_is_refused(tmp_path):
    from ecvt.sources import SourcesError, load

    with pytest.raises(SourcesError, match="rate_limit_per_s"):
        load(_yaml(tmp_path, "dev", ", rate_limit_per_s: 0") / "ecvt.yaml")


# ------------------------------------------------------------------ rate limit


@pytest.mark.parametrize(("env", "rate"), [("dev", None), ("staging", 20.0), ("prod", 5.0)])
def test_default_rate_by_environment(env, rate):
    assert run_safety.build(base_url=BASE, environment=env).rate_per_s == rate


async def test_the_rate_limit_spaces_requests():
    safety = RunSafety(environment="dev", base_url=BASE, rate_per_s=10)
    started = time.monotonic()
    _, seen = await _run([scenario(setup=[], action=_get(), repeat=4)], safety)
    assert len(seen) == 4 and time.monotonic() - started >= 0.29  # three gaps of 0.1 s


# ------------------------------------------------------------------ kill switch


async def test_the_kill_switch_sends_nothing(tmp_path):
    stop = tmp_path / "STOP"
    stop.touch()
    records, seen = await _run([scenario(), scenario(id="sc-002")], RunSafety(base_url=BASE, kill_file=stop))
    assert seen == [] and [r.outcome for r in records] == [RunOutcome.STOPPED] * 2
    assert "kill switch" in records[0].note


async def test_the_kill_switch_stops_a_run_midway(tmp_path):
    stop = tmp_path / "STOP"
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        stop.touch()  # someone pulls the switch during the first scenario
        return httpx.Response(200, json={"balance": 1})

    safety = RunSafety(base_url=BASE, kill_file=stop)
    scenarios = [scenario(id=f"sc-00{i}", setup=[], action=_get(), repeat=2) for i in (1, 2, 3)]
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url=BASE) as client:
        records = await run_scenarios(scenarios, _config(safety), client)
    assert len(seen) == 1
    assert records[0].actions[1].error_type is ErrorType.STOPPED
    assert [r.outcome for r in records[1:]] == [RunOutcome.STOPPED] * 2


def test_the_kill_file_defaults_to_the_out_dir_or_the_env(tmp_path, monkeypatch):
    monkeypatch.delenv(run_safety.KILL_ENV, raising=False)
    assert run_safety.build(base_url=BASE, out_dir=tmp_path).kill_file == tmp_path / "STOP"
    monkeypatch.setenv(run_safety.KILL_ENV, str(tmp_path / "halt"))
    assert run_safety.build(base_url=BASE, out_dir=tmp_path).kill_file == tmp_path / "halt"


def test_the_managers_execution_stage_gets_the_runs_safety():
    from agents.a01_manager.runners import _plugin

    safety = run_safety.activate(RunSafety(environment="prod", base_url=BASE))
    try:
        assert _plugin({"slots": {"plugin": "rest_api"}}).context.safety is safety
    finally:
        run_safety.activate(None)


# ------------------------------------------------------------------ servers


@pytest.fixture
def trigger(tmp_path):
    made: list[ThreadingHTTPServer] = []

    def start(token: str | None, **kw: Any) -> str:
        config = ts.TriggerConfig(token=token, out_root=tmp_path / "triggered", page_runs=True, **kw)
        httpd = ts.build_server("127.0.0.1", 0, config, lambda req, cfg, out: {"status": "completed"})
        threading.Thread(target=httpd.serve_forever, args=(0.05,), daemon=True).start()
        made.append(httpd)
        return f"http://127.0.0.1:{httpd.server_address[1]}"

    yield start
    for httpd in made:
        httpd.shutdown()
        httpd.server_close()


def _post(url: str, body: dict[str, Any], token: str | None = None) -> tuple[int, dict[str, Any]]:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", **({ts.TOKEN_HEADER: token} if token else {})})  # fmt: skip
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


WALLET = {"target": "examples/wallet-api", "plugin": "rest_api"}


def test_post_runs_needs_a_token_even_on_loopback(trigger):
    url = trigger(None)
    status, body = _post(f"{url}/runs?wait=true", WALLET)
    assert status == 403 and ts.TOKEN_ENV in body["error"]
    with urllib.request.urlopen(f"{url}/health", timeout=10) as resp:
        health = json.loads(resp.read())
    assert health["runs"] is False and ts.TOKEN_ENV in health["runs_off"]


def test_a_callback_off_the_allowlist_is_refused(trigger):
    url = trigger("s3cret")
    for bad in ("https://hooks.example.org/x", "file:///etc/passwd", "http://u:p" + "@127.0.0.1/x"):
        status, body = _post(f"{url}/runs?wait=true", {**WALLET, "callback_url": bad}, "s3cret")
        assert status == 400 and "callback_url" in body["error"], bad


def test_callback_hosts_come_from_the_env():
    assert ts.callback_hosts({ts.CALLBACK_HOSTS_ENV: "n8n.example.org, Hooks.Example.org"}) == (
        ts.LOOPBACK | {"n8n.example.org", "hooks.example.org"})


def test_an_allowed_callback_gets_the_public_job_once_and_no_redirect(trigger):
    got: list[dict[str, Any]] = []

    class Hook(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(302 if self.path == "/redirect" else 204)
            self.send_header("Location", "http://elsewhere.example.org/")
            self.end_headers()

        def log_message(self, *args: Any) -> None:
            pass

    hook = ThreadingHTTPServer(("127.0.0.1", 0), Hook)
    threading.Thread(target=hook.serve_forever, args=(0.05,), daemon=True).start()
    try:
        url = trigger("s3cret")
        hook_url = f"http://127.0.0.1:{hook.server_address[1]}"
        status, body = _post(f"{url}/runs?wait=true", {**WALLET, "callback_url": f"{hook_url}/done"}, "s3cret")
        assert status == 200 and len(got) == 1 and got[0]["run_id"] == body["run_id"]
        assert got[0]["status"] == "completed" and "catch_rate" not in json.dumps(got[0])
        assert ts.send_callback(f"{hook_url}/redirect", {"x": 1}) == {"status": 302}  # not followed
        assert len(got) == 2
    finally:
        hook.shutdown()
        hook.server_close()


def test_the_eval_server_has_no_network_listener(monkeypatch):
    """ecvt-eval speaks MCP over stdio only: nothing to authenticate, nothing reachable."""
    from ecvt import eval_server

    transports: list[str] = []
    monkeypatch.setattr(type(eval_server.build_server()), "run", lambda self, transport="stdio", **k: transports.append(transport))
    eval_server.main()
    assert transports == ["stdio"]
