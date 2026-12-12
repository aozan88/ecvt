"""What every plugin owes (ADR 0010, 0013; M8-T13), checked on every plugin `plugins/`
registers. A run, the a05 CLI and the a05 eval all execute through `plugin.execute()`,
so this contract is what they rely on.

- loading: a registered plugin with no implementation is refused by name, never
  replaced by another plugin;
- `execute`: one record per scenario, in order, ids and categories kept; a target that
  answers nothing is a record, not an exception (ADR 0006);
- `domain_rules`: unique ids, and a rule says nothing (None) or returns a RuleCheck;
- `discover_domain`: None or a mapping.
"""

from __future__ import annotations

import asyncio
import inspect
import re
from typing import Any

import httpx
import pytest

from agents.a05_execution.agent import execute_with
from agents.a05_execution.agent import main as a05_main
from ecvt.results import ExecutionRecord, RunOutcome, read_executions_jsonl
from ecvt.schema import Scenario
from ecvt.scoring import RuleCheck
from plugins._base.plugin import Plugin, PluginContext, PluginError, available, load

BASE = "http://wallet.test"


def _implemented() -> list[str]:
    out = []
    for name in available():
        try:
            load(name, PluginContext(base_url=BASE))
            out.append(name)
        except PluginError:
            pass
    return out


IMPLEMENTED = _implemented()


def _scenarios() -> list[Scenario]:
    account = {"name": "mk", "method": "POST", "path": "/accounts",
               "body": {"owner": "alice", "initial_balance": 50.0}, "save": {"src": "id"}}  # fmt: skip
    return [
        Scenario.model_validate({"id": "pc-1", "title": "read a balance", "category": "happy", "rationale": "r",
                                 "setup": [account], "action": {"name": "read", "method": "GET",
                                                                "path": "/accounts/{src}/balance"},
                                 "expectation": {"expected_status": [200], "expected_behavior": "b"}}),
        Scenario.model_validate({"id": "pc-2", "title": "an unknown account", "category": "negative",
                                 "rationale": "r", "action": {"name": "read", "method": "GET",
                                                              "path": "/no-such-route"},
                                 "expectation": {"expected_status": [404], "expected_behavior": "b"}}),
    ]  # fmt: skip


def test_the_registry_knows_implemented_plugins_and_refuses_stubs():
    assert {"rest_api", "wallet"} <= set(IMPLEMENTED)
    for name in sorted(set(available()) - set(IMPLEMENTED)):
        with pytest.raises(PluginError, match="no implementation"):
            load(name, PluginContext(base_url=BASE))
    with pytest.raises(PluginError, match="unknown plugin"):
        load("no_such_plugin", PluginContext(base_url=BASE))


@pytest.mark.parametrize("name", IMPLEMENTED)
def test_a_plugin_declares_who_it_is(name):
    plugin = load(name, PluginContext(base_url=BASE))
    assert isinstance(plugin, Plugin) and type(plugin).name == name
    assert re.fullmatch(r"\d+\.\d+\.\d+", type(plugin).version)
    assert inspect.iscoroutinefunction(type(plugin).execute)


@pytest.mark.parametrize("name", IMPLEMENTED)
def test_execute_returns_one_record_per_scenario_in_order(name, wallet_app: Any):
    transport = httpx.ASGITransport(app=wallet_app, raise_app_exceptions=False)
    plugin = execute_with(name, BASE, transport=transport, retries=0, backoff_s=0.0)
    scenarios = _scenarios()
    records = asyncio.run(plugin.execute(scenarios))
    assert [type(r) for r in records] == [ExecutionRecord, ExecutionRecord]
    assert [(r.scenario_id, r.category) for r in records] == [(s.id, s.category) for s in scenarios]
    assert [r.actions[0].status_code for r in records] == [200, 404]
    assert all(r.outcome is RunOutcome.COMPLETED for r in records)


@pytest.mark.parametrize("name", IMPLEMENTED)
def test_a_target_that_answers_nothing_is_a_record_not_an_exception(name):
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    plugin = execute_with(name, BASE, transport=httpx.MockTransport(refuse), retries=0, backoff_s=0.0)
    records = asyncio.run(plugin.execute(_scenarios()))
    assert [r.scenario_id for r in records] == ["pc-1", "pc-2"]
    assert all(r.outcome is not RunOutcome.COMPLETED for r in records)


@pytest.mark.parametrize("name", IMPLEMENTED)
def test_domain_rules_and_discovery_keep_their_shape(name, wallet_app: Any):
    plugin = execute_with(name, BASE, transport=httpx.ASGITransport(app=wallet_app), retries=0, backoff_s=0.0)
    rules = plugin.domain_rules()
    assert len({r.id for r in rules}) == len(rules)
    scenarios = _scenarios()
    records = asyncio.run(plugin.execute(scenarios))
    for rule in rules:
        for s, r in zip(scenarios, records, strict=True):
            got = rule.check(s, r)
            assert got is None or isinstance(got, RuleCheck), rule.id
    found = asyncio.run(plugin.discover_domain())
    assert found is None or isinstance(found, dict)


def test_the_a05_cli_executes_through_the_plugin(tmp_path, monkeypatch, wallet_app: Any):
    calls: list[str] = []
    import agents.a05_execution.agent as a05

    def through(name: str, base_url: str, **context: Any) -> Plugin:
        calls.append(name)
        return execute_with(name, base_url, transport=httpx.ASGITransport(app=wallet_app), **context)

    monkeypatch.setattr(a05, "execute_with", through)
    (tmp_path / "s.jsonl").write_text("".join(sc.model_dump_json() + "\n" for sc in _scenarios()))
    out = tmp_path / "e.jsonl"
    assert a05_main(["--scenarios", str(tmp_path / "s.jsonl"), "--base-url", BASE, "--plugin", "wallet",
                     "--out", str(out)]) == 0  # fmt: skip
    assert calls == ["wallet"] and [r.scenario_id for r in read_executions_jsonl(out)] == ["pc-1", "pc-2"]
    assert a05_main(["--scenarios", str(tmp_path / "s.jsonl"), "--plugin", "nowhere"]) == 1
