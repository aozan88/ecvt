"""M8-T5: the test-data lifecycle. Names carry the run's prefix, every resource a run
creates is torn down after its scenario, and the end of the run verifies it is gone
(`cleanup.json`). Against an in-memory API with deletes; offline, $0."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import httpx
import pytest

from ecvt.execution import RunnerConfig, run_scenarios
from ecvt.results import ErrorType, RunOutcome
from ecvt.run_safety import RunSafety
from ecvt.schema import Scenario
from ecvt.sources import SourcesError, load
from ecvt.test_data import ResourceRule, TestDataContract, TestDataRun

BASE = "http://api.test"
CONTRACT = TestDataContract(
    prefix="ecvt-", name_fields=["owner"],
    resources=[ResourceRule(create="POST /accounts", id="id", delete="DELETE /accounts/{id}")],
)  # fmt: skip


class Api:
    """Accounts with create, read and delete; transfers that are never deleted."""

    def __init__(self, *, delete_keeps: bool = False, hide_id: bool = False) -> None:
        self.accounts: dict[str, dict[str, Any]] = {}
        self.log: list[str] = []
        self.n = 0
        self.delete_keeps, self.hide_id = delete_keeps, hide_id

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path, request.method
        self.log.append(f"{method} {path}")
        if method == "POST" and path == "/accounts":
            body = json.loads(request.content)
            if body.get("owner", "").endswith("bad"):
                return httpx.Response(400, json={"detail": "bad owner"})
            self.n += 1
            rid = f"a{self.n}"
            self.accounts[rid] = body
            return httpx.Response(201, json={"owner": body["owner"]} if self.hide_id else {"id": rid, **body})
        if match := re.fullmatch(r"/accounts/(\w+)", path):
            rid = match.group(1)
            if rid not in self.accounts:
                return httpx.Response(404, json={"detail": "no such account"})
            if method == "DELETE":
                if not self.delete_keeps:
                    del self.accounts[rid]
                return httpx.Response(204)
            return httpx.Response(200, json={"id": rid, **self.accounts[rid]})
        if method == "POST" and path == "/transfers":
            return httpx.Response(201, json={"transfer_id": "t1"})
        return httpx.Response(404)


def _scenario(sid: str = "sc-1", owners: tuple[str, ...] = ("alice", "bob"), **extra: Any) -> Scenario:
    setup = [{"name": f"create_{i}", "method": "POST", "path": "/accounts", "body": {"owner": o},
              "save": {f"acc{i}": "id"}} for i, o in enumerate(owners)]  # fmt: skip
    return Scenario.model_validate({
        "id": sid, "title": "t", "category": "edge", "rationale": "r", "setup": setup,
        "action": {"name": "transfer", "method": "POST", "path": "/transfers",
                   "body": {"from_account": "{acc0}", "to_account": "{acc1}", "amount": 1}},
        "expectation": {"expected_status": [201], "expected_behavior": "moved",
                        "probes": [{"name": "read", "method": "GET", "path": "/accounts/{acc0}"}]},
        **extra,
    })  # fmt: skip


async def _run(scenarios: list[Scenario], api: Api, lifecycle: TestDataRun | None,
               safety: RunSafety | None = None) -> list[Any]:  # fmt: skip
    config = RunnerConfig(base_url=BASE, max_transport_retries=0, backoff_s=0, test_data=lifecycle, safety=safety)
    async with httpx.AsyncClient(transport=httpx.MockTransport(api), base_url=BASE) as client:
        return await run_scenarios(scenarios, config, client)


# ------------------------------------------------------------------ the contract


def _yaml(root: Path, test_data: str) -> Path:
    (root / "ecvt.yaml").write_text(
        "version: 1\nproject: p\nsources:\n  - id: api\n    type: target\n    base_url: http://api.test\n"
        f"    environment: dev\n    test_data: {test_data}\n",
        encoding="utf-8",
    )
    return root / "ecvt.yaml"


def test_the_contract_lives_on_the_target_in_ecvt_yaml(tmp_path):
    path = _yaml(tmp_path, "{prefix: qa-, name_fields: [owner], resources: "
                           "[{create: POST /accounts, delete: 'DELETE /accounts/{id}'}], required: true}")
    (target,) = load(path).of_type("target")
    assert target.test_data.prefix == "qa-" and target.test_data.required is True
    assert target.test_data.resources[0].gone_status == [404, 410]


@pytest.mark.parametrize(("bad", "why"), [
    ("{prefix: 'Bad Prefix'}", "prefix"),
    ("{resources: [{create: POST /accounts, delete: DELETE /accounts}]}", "{id}"),
    ("{resources: [{create: '/accounts', delete: 'DELETE /accounts/{id}'}]}", "METHOD /path"),
    ("{resources: [{create: POST /a, delete: 'DELETE /a/{id}/{other}'}]}", "only {id}"),
    ("{cleanup: true}", "cleanup"),
])  # fmt: skip
def test_a_broken_contract_is_refused(tmp_path, bad, why):
    with pytest.raises(SourcesError, match=re.escape(why)):
        load(_yaml(tmp_path, bad))


def test_names_get_the_run_prefix_and_placeholders_do_not():
    lifecycle = TestDataRun(contract=CONTRACT, tag="ab12cd")
    stamped = lifecycle.stamp(_scenario(owners=("alice", "ecvt-ab12cd-bob")))
    assert [s.body["owner"] for s in stamped.setup] == ["ecvt-ab12cd-alice", "ecvt-ab12cd-bob"]
    assert stamped.action.body["from_account"] == "{acc0}"
    assert TestDataRun(contract=None).stamp(_scenario()) == _scenario()


# ------------------------------------------------------------------ teardown and verification


async def test_everything_created_is_deleted_and_verified_gone():
    api, lifecycle = Api(), TestDataRun(contract=CONTRACT)
    records = await _run([_scenario("sc-1"), _scenario("sc-2")], api, lifecycle)
    assert all(r.outcome is RunOutcome.COMPLETED for r in records)
    assert api.accounts == {}
    assert [s.endpoint for s in records[0].teardown] == ["DELETE /accounts/a2", "DELETE /accounts/a1"]
    assert all(c["create"] == "POST /accounts" for r in records for c in r.created)
    owners = [line for line in api.log if line.startswith("POST /accounts")]
    assert len(owners) == 4
    report = lifecycle.report
    assert report == {"contract": True, "prefix": lifecycle.stamp_prefix, "created": 4, "deleted": 4,
                      "verified": 4, "leftover": [], "ok": True, "required": False}  # fmt: skip
    # each scenario is cleaned (and only then) before the next one starts
    assert api.log[:7] == ["POST /accounts", "POST /accounts", "POST /transfers", "GET /accounts/a1",
                           "DELETE /accounts/a2", "DELETE /accounts/a1", "POST /accounts"]


async def test_a_failed_setup_still_undoes_what_it_made():
    api, lifecycle = Api(), TestDataRun(contract=CONTRACT)
    (record,) = await _run([_scenario(owners=("alice", "bad"))], api, lifecycle)
    assert record.outcome is RunOutcome.SETUP_FAILED
    assert [s.endpoint for s in record.teardown] == ["DELETE /accounts/a1"]
    assert api.accounts == {} and lifecycle.report["ok"] is True


async def test_a_delete_that_keeps_the_data_is_caught_at_the_end():
    api, lifecycle = Api(delete_keeps=True), TestDataRun(contract=CONTRACT)
    await _run([_scenario()], api, lifecycle)
    report = lifecycle.report
    assert report["ok"] is False and report["deleted"] == 2 and report["verified"] == 0
    assert {x["id"] for x in report["leftover"]} == {"a1", "a2"}
    assert "GET /accounts/a1 answered 200, not [404, 410]" in report["leftover"][0]["reason"]


async def test_a_resource_without_an_id_is_reported_not_guessed():
    api, lifecycle = Api(hide_id=True), TestDataRun(contract=CONTRACT.model_copy(update={"name_fields": []}))
    await _run([_scenario(owners=("alice",), action={"name": "noop", "method": "GET", "path": "/accounts/x"},
                          expectation={"expected_status": [404], "expected_behavior": "none"})], api, lifecycle)  # fmt: skip
    (left,) = lifecycle.report["leftover"]
    assert left["id"] is None and "no 'id' in the response" in left["reason"]


async def test_a_scenarios_own_teardown_runs_after_its_probes():
    api, lifecycle = Api(), TestDataRun(contract=None)
    sc = _scenario(owners=("alice", "bob"), teardown=[
        {"name": "drop_a", "method": "DELETE", "path": "/accounts/{acc0}"},
        {"name": "drop_b", "method": "DELETE", "path": "/accounts/{acc1}"},
    ])  # fmt: skip
    (record,) = await _run([sc], api, lifecycle)
    assert [s.status_code for s in record.teardown] == [204, 204] and api.accounts == {}
    assert api.log.index("GET /accounts/a1") < api.log.index("DELETE /accounts/a1")


async def test_without_a_contract_the_writes_are_counted_not_hidden():
    api, lifecycle = Api(), TestDataRun(contract=None)
    await _run([_scenario()], api, lifecycle)
    assert lifecycle.report == {"contract": False, "writes": 3, "leftover": [], "ok": False}
    assert len(api.accounts) == 2  # nothing deleted: the contract would say how


async def test_a_kill_switch_leaves_data_and_says_so(tmp_path):
    stop = tmp_path / "STOP"
    api = Api()

    def pull_after_create(request: httpx.Request) -> httpx.Response:
        response = api(request)
        if request.url.path == "/transfers":
            stop.touch()
        return response

    lifecycle = TestDataRun(contract=CONTRACT)
    config = RunnerConfig(base_url=BASE, max_transport_retries=0, test_data=lifecycle,
                          safety=RunSafety(base_url=BASE, kill_file=stop))  # fmt: skip
    async with httpx.AsyncClient(transport=httpx.MockTransport(pull_after_create), base_url=BASE) as client:
        (record,) = await run_scenarios([_scenario()], config, client)
    assert {s.error_type for s in record.teardown} == {ErrorType.STOPPED}
    assert lifecycle.report["ok"] is False and len(lifecycle.report["leftover"]) == 2
    assert all("kill switch" in x["reason"] for x in lifecycle.report["leftover"])


# ------------------------------------------------------------------ ecvt run


def test_ecvt_run_writes_cleanup_json_and_fails_a_required_contract(tmp_path, monkeypatch, capsys):
    from ecvt import cli, execution

    api = Api(delete_keeps=True)
    real = httpx.AsyncClient
    monkeypatch.setattr(execution.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(api), **kw))  # fmt: skip
    target = tmp_path / "target"
    target.mkdir()
    (target / "openapi.json").write_text("{}")
    _yaml(target, "{name_fields: [owner], resources: [{create: POST /accounts, delete: 'DELETE /accounts/{id}'}], "
                  "required: true}")  # fmt: skip
    scenarios = tmp_path / "scenarios.jsonl"
    scenarios.write_text(_scenario().model_dump_json() + "\n")
    out = tmp_path / "out"
    argv = ["run", "--target", str(target), "--scenarios", str(scenarios), "--base-url", BASE,
            "--out-dir", str(out), "--no-judge"]  # fmt: skip
    assert cli.main(argv) == 1
    captured = capsys.readouterr()
    assert "test data left on the target" in captured.err and "2 LEFT" in captured.out
    report = json.loads((out / "cleanup.json").read_text())
    assert report["created"] == 2 and report["ok"] is False
    assert all(json.loads(line)["created"] for line in (out / "executions.jsonl").read_text().splitlines())

    api.delete_keeps = False
    assert cli.main(argv) == 0 and json.loads((out / "cleanup.json").read_text())["ok"] is True
