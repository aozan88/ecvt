"""Run traces (M4-T7, ADR 0024): off by default, one trace per run, never fails a run."""

from __future__ import annotations

import asyncio
import contextvars
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
import pytest

from ecvt import tracing
from ecvt.cli import main
from ecvt.llm import structured_call
from tests.test_cli import live_target, scenarios_file  # noqa: F401 — pytest fixtures
from tests.test_scenario_generator import FakeClient, FakeToolUse


@pytest.fixture
def exported(monkeypatch) -> list[dict[str, Any]]:
    """Tracing on, with every POST captured instead of sent."""
    monkeypatch.setenv(tracing.ENDPOINT_ENV, "http://collector.test/api/public/otel")
    monkeypatch.setenv(tracing.HEADERS_ENV, "Authorization=Basic%20abc,x-extra=1")
    posts: list[dict[str, Any]] = []

    def post(url: str, *, json: Any, headers: dict[str, str], timeout: float) -> httpx.Response:
        posts.append({"url": url, "json": json, "headers": headers})
        return httpx.Response(200, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    return posts


def spans_of(payload: dict[str, Any]) -> list[dict[str, Any]]:
    return payload["resourceSpans"][0]["scopeSpans"][0]["spans"]


def attrs(span: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for a in span["attributes"]:
        (kind, value), = a["value"].items()
        out[a["key"]] = int(value) if kind == "intValue" else value
    return out


def test_off_by_default_sends_nothing(monkeypatch):
    monkeypatch.delenv(tracing.ENDPOINT_ENV, raising=False)
    monkeypatch.setattr(httpx, "post", lambda *a, **k: pytest.fail("no export while off"))
    with tracing.span("root") as root:
        root.set_attrs({"x": 1})
        with tracing.span("child") as child:
            assert child is tracing.NO_SPAN


def test_one_trace_follows_tasks_threads_and_copied_contexts(exported):
    def threaded(name: str) -> None:
        with tracing.span(name):
            pass

    async def task(i: int) -> None:
        with tracing.span(f"task {i}"):
            await asyncio.to_thread(threaded, f"thread {i}")

    async def both() -> None:
        await asyncio.gather(task(1), task(2))

    def pooled() -> None:
        threaded("pooled")

    with tracing.span("root"):
        asyncio.run(both())
        with ThreadPoolExecutor(1) as pool:
            pool.submit(contextvars.copy_context().run, pooled).result()

    assert len(exported) == 1
    spans = spans_of(exported[0]["json"])
    by_name = {s["name"]: s for s in spans}
    root = by_name["root"]
    assert "parentSpanId" not in root
    assert {s["traceId"] for s in spans} == {root["traceId"]}
    assert by_name["task 1"]["parentSpanId"] == root["spanId"]
    assert by_name["thread 2"]["parentSpanId"] == by_name["task 2"]["spanId"]
    assert by_name["pooled"]["parentSpanId"] == root["spanId"]
    assert len(root["traceId"]) == 32 and len(root["spanId"]) == 16
    assert exported[0]["url"] == "http://collector.test/api/public/otel/v1/traces"
    assert exported[0]["headers"] == {"Authorization": "Basic abc", "x-extra": "1"}


def test_a_failed_span_is_marked_and_the_error_still_raises(exported):
    with pytest.raises(ValueError), tracing.span("root"):
        raise ValueError("boom")
    (root,) = spans_of(exported[0]["json"])
    assert root["status"] == {"code": 2, "message": "ValueError: boom"}


def test_export_failure_is_reported_not_raised(monkeypatch, capsys):
    monkeypatch.setenv(tracing.ENDPOINT_ENV, "http://127.0.0.1:9")

    def refuse(url: str, **_: Any) -> httpx.Response:
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(httpx, "post", refuse)
    with tracing.span("root"):
        pass
    assert "trace export to http://127.0.0.1:9/v1/traces failed" in capsys.readouterr().out


def test_input_tokens_include_cached_ones_as_otel_counts_them():
    class Usage:
        input_tokens, output_tokens, cache_read_tokens, cache_write_tokens = 724, 221, 2217, 10

        def cost_usd(self) -> float:
            return 0.0002

    a = tracing.generation_attributes(model="m", usage=Usage(), attempt=1, stop_reason="tool_use")
    assert a["gen_ai.usage.input_tokens"] == 724 + 2217 + 10
    assert a["gen_ai.usage.cache_read_input_tokens"] == 2217
    assert a["gen_ai.response.finish_reasons"] == ["tool_use"]


def test_model_call_is_a_generation_with_tokens_and_cost_but_no_text(exported):
    client = FakeClient([FakeToolUse(name="answer", input={"answer": "ok"})])
    with tracing.span("root"):
        structured_call(
            system="SECRET-SYSTEM", user="SECRET-USER",
            tool={"name": "answer", "input_schema": {"type": "object"}},
            validate=lambda data: None, client=client, model="claude-haiku-5-5",
        )  # fmt: skip
    payload = exported[0]["json"]
    (call,) = [s for s in spans_of(payload) if s["name"] == "answer"]
    a = attrs(call)
    assert a["gen_ai.request.model"] == "claude-haiku-5-5"
    assert a["gen_ai.usage.input_tokens"] > 0 and a["gen_ai.usage.output_tokens"] > 0
    assert a["gen_ai.usage.cost"] > 0
    assert "gen_ai.usage.cost" in a
    assert a["langfuse.observation.type"] == "generation"
    assert a["ecvt.attempt"] == 1
    assert "SECRET" not in json.dumps(payload)


def test_cli_run_is_one_trace_with_stages_and_scenarios(
    live_target, scenarios_file, tmp_path, exported, monkeypatch  # noqa: F811
):
    monkeypatch.setenv(tracing.SESSION_ENV, "unit")
    out = tmp_path / "artifacts"
    code = main(["run", "--scenarios", str(scenarios_file), "--base-url", live_target,
                 "--out-dir", str(out), "--no-judge"])  # fmt: skip
    assert code == 0
    assert len(exported) == 1
    spans = spans_of(exported[0]["json"])
    names = [s["name"] for s in spans]
    for stage in ("generate", "execute", "evaluate", "ecvt run"):
        assert stage in names
    assert sum(n.startswith("scenario ") for n in names) == 3
    root = next(s for s in spans if s["name"] == "ecvt run")
    a = attrs(root)
    assert a["ecvt.scenarios"] == 3 and a["session.id"] == "unit"
    assert a["ecvt.run_dir"] == str(out)
    # The same trace lands next to the run, for when no collector was listening.
    assert json.loads(Path(out, "trace.json").read_text()) == exported[0]["json"]
