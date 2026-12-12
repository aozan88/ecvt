"""Execution runner — runs scenarios against a live target over HTTP (M1-T3).

Makes no model calls: this is plain httpx. For each scenario it runs `setup` in
order, captures ids into bindings, fires the `action` (`repeat` times in series,
`concurrency` copies in parallel each time), then runs the read-only `probes`.

Two rules shape the error handling (ADR 0006):

1. Nothing raises. Transport failures and unbound placeholders become
   `StepResult`s with `outcome=error`, so one broken scenario never stops the
   chain and Evaluation can still score what happened.
2. **An HTTP response is never retried** — not even a 500. A received status is
   the observation ECVT exists to make, and retrying a non-idempotent write
   would quietly mask the very idempotency bugs the adversarial scenarios probe.
   Only failures that produced no response at all are retried.
"""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass
from typing import Any

import httpx

from ecvt import tracing
from ecvt.results import (
    ErrorType,
    ExecutionRecord,
    RunOutcome,
    StepOutcome,
    StepResult,
)
from ecvt.schema import HttpMethod, HttpStep, Scenario

PLACEHOLDER = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")
DEFAULT_BASE_URL = "http://localhost:8000"


@dataclass
class RunnerConfig:
    base_url: str = DEFAULT_BASE_URL
    timeout_s: float = 10.0
    max_transport_retries: int = 2
    """Retries for failures that produced no HTTP response. Never for a status."""

    backoff_s: float = 0.25
    max_parallel: int = 20
    """Ceiling on in-flight requests, so a stress scenario cannot exhaust sockets."""

    safety: Any = None
    """`ecvt.run_safety.RunSafety` (M8-T4): environment, host allowlist, rate limit, kill
    switch. None: no checks (tests, the in-process eval adapters)."""

    test_data: Any = None
    """`ecvt.test_data.TestDataRun` (M8-T5): name prefix, created resources, teardown and
    the end-of-run cleanup check. None: none of it (tests, the eval adapters)."""


class _PlaceholderError(ValueError):
    """An unbound {name} — surfaced as a StepResult, never raised to callers."""


def _resolve_text(text: str, bindings: dict[str, str]) -> str:
    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in bindings:
            raise _PlaceholderError(
                f"{{{key}}} is not bound; no earlier step saved it "
                f"(bound: {sorted(bindings) or 'nothing'})"
            )
        return str(bindings[key])

    return PLACEHOLDER.sub(replace, text)


def _resolve_value(value: Any, bindings: dict[str, str]) -> Any:
    if isinstance(value, str):
        resolved = _resolve_text(value, bindings)
        # A placeholder standing alone keeps the bound value's own type.
        match = PLACEHOLDER.fullmatch(value)
        if match:
            return bindings[match.group(1)]
        return resolved
    if isinstance(value, dict):
        return {k: _resolve_value(v, bindings) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve_value(v, bindings) for v in value]
    return value


def _extract(payload: Any, dotted: str) -> Any:
    """Read a dotted path out of a JSON response; raises KeyError when absent."""
    current = payload
    for part in dotted.split("."):
        if isinstance(current, list):
            try:
                current = current[int(part)]
                continue
            except (ValueError, IndexError) as exc:
                raise KeyError(dotted) from exc
        if not isinstance(current, dict) or part not in current:
            raise KeyError(dotted)
        current = current[part]
    return current


def _build(client: httpx.AsyncClient, step: HttpStep, path: str, body: Any, query: Any) -> httpx.Request:
    kwargs: dict[str, Any] = {}
    if query:
        kwargs["params"] = query
    if step.headers:
        kwargs["headers"] = step.headers
    if body is not None and step.method is not HttpMethod.GET:
        kwargs["json"] = body
    return client.build_request(step.method.value, path, **kwargs)


async def run_step(
    client: httpx.AsyncClient,
    step: HttpStep,
    bindings: dict[str, str],
    config: RunnerConfig,
) -> StepResult:
    """Send one step. Always returns a StepResult; never raises."""
    base = StepResult(name=step.name, endpoint=step.endpoint, outcome=StepOutcome.OK)

    try:
        path = _resolve_text(step.path, bindings)
        body = _resolve_value(step.body, bindings) if step.body is not None else None
        query = _resolve_value(step.query, bindings) if step.query else None
    except _PlaceholderError as exc:
        return base.model_copy(
            update={
                "outcome": StepOutcome.ERROR,
                "error": str(exc),
                "error_type": ErrorType.PLACEHOLDER,
            }
        )

    started = time.perf_counter()
    last_error: Exception | None = None
    used_attempts = 0

    try:
        request = _build(client, step, path, body, query)
    except Exception as exc:  # noqa: BLE001 — a URL httpx cannot build is this step's problem only
        return base.model_copy(update={"outcome": StepOutcome.ERROR, "error_type": ErrorType.TRANSPORT,
                                       "error": f"{type(exc).__name__}: {exc}"})  # fmt: skip
    safety = config.safety
    if safety is not None:
        from ecvt.run_safety import RunRefused, RunStopped

        try:
            safety.check(request.method, str(request.url))
        except (RunRefused, RunStopped) as exc:
            kind = ErrorType.STOPPED if isinstance(exc, RunStopped) else ErrorType.REFUSED
            return base.model_copy(update={"url": str(request.url), "outcome": StepOutcome.ERROR,
                                           "error": str(exc), "error_type": kind})  # fmt: skip

    for attempt in range(1, config.max_transport_retries + 2):
        used_attempts = attempt
        try:
            if safety is not None:
                await safety.throttle()
            response = await client.send(request)
        except httpx.TimeoutException as exc:
            last_error, error_type = exc, ErrorType.TIMEOUT
        except httpx.ConnectError as exc:
            last_error, error_type = exc, ErrorType.CONNECT
        except httpx.TransportError as exc:
            last_error, error_type = exc, ErrorType.TRANSPORT
        except Exception as exc:  # noqa: BLE001 — nothing may escape (ADR 0006)
            # Anything else the client stack throws (a broken transport, an
            # app exception surfacing in-process) is still only this step's
            # problem, so it is recorded and the chain continues.
            last_error, error_type = exc, ErrorType.TRANSPORT
            break
        else:
            # A response arrived. Whatever its status, this is the observation.
            elapsed = (time.perf_counter() - started) * 1000
            try:
                parsed: Any = response.json()
                text = None
            except ValueError:
                parsed, text = None, response.text[:4000]
            return base.model_copy(
                update={
                    "url": str(response.request.url),
                    "request_body": body if isinstance(body, dict) else None,
                    "status_code": response.status_code,
                    "response_json": parsed,
                    "response_text": text,
                    "elapsed_ms": elapsed,
                    "attempts": attempt,
                }
            )

        if attempt <= config.max_transport_retries:
            await asyncio.sleep(config.backoff_s * attempt)

    return base.model_copy(
        update={
            "request_body": body if isinstance(body, dict) else None,
            "elapsed_ms": (time.perf_counter() - started) * 1000,
            "attempts": used_attempts,
            "outcome": StepOutcome.ERROR,
            "error": f"{type(last_error).__name__}: {last_error}",
            "error_type": error_type,
        }
    )


def _apply_saves(step: HttpStep, result: StepResult, bindings: dict[str, str]) -> str | None:
    """Bind this step's `save` captures. Returns an error message on failure."""
    if not step.save:
        return None
    for key, path in step.save.items():
        try:
            bindings[key] = _extract(result.response_json, path)
        except KeyError:
            return f"step '{step.name}' has no '{path}' in its response to save as {{{key}}}"
    return None


async def run_scenario(
    scenario: Scenario,
    client: httpx.AsyncClient,
    config: RunnerConfig,
) -> ExecutionRecord:
    """Run one scenario end to end. Always returns a record; never raises."""
    with tracing.span(f"scenario {scenario.id}", {"ecvt.scenario_id": scenario.id,
                      "ecvt.category": scenario.category.value}) as sp:  # fmt: skip
        record = await _run_scenario(scenario, client, config)
        sp.set_attrs({"ecvt.outcome": record.outcome.value,
                      "ecvt.requests": len(record.setup) + len(record.actions) + len(record.probes)})
        return record


async def _run_scenario(
    scenario: Scenario,
    client: httpx.AsyncClient,
    config: RunnerConfig,
) -> ExecutionRecord:
    started = time.perf_counter()
    bindings: dict[str, str] = {}
    record = ExecutionRecord(
        scenario_id=scenario.id,
        category=scenario.category.value,
        base_url=config.base_url,
        outcome=RunOutcome.COMPLETED,
    )

    # --- setup: must succeed, or there is nothing meaningful to test
    for step in scenario.setup:
        result = await run_step(client, step, bindings, config)
        record.setup.append(result)

        if result.is_error:
            record.outcome = RunOutcome.SETUP_FAILED
            record.note = f"setup step '{step.name}' never reached the target: {result.error}"
            break
        if result.http_failed:
            record.outcome = RunOutcome.SETUP_FAILED
            record.note = (
                f"setup step '{step.name}' returned {result.status_code}; "
                "preconditions were not established"
            )
            break
        if config.test_data is not None:
            record.created += config.test_data.created_by(step, result)
        capture_error = _apply_saves(step, result, bindings)
        if capture_error:
            record.outcome = RunOutcome.SETUP_FAILED
            record.note = capture_error
            result.outcome = StepOutcome.ERROR
            result.error = capture_error
            result.error_type = ErrorType.CAPTURE
            break

    record.bindings = dict(bindings)

    if record.outcome is RunOutcome.SETUP_FAILED:
        await _teardown(scenario, record, client, config)  # undo the setup steps that did succeed
        record.elapsed_ms = (time.perf_counter() - started) * 1000
        return record

    # --- action: `repeat` rounds, `concurrency` copies in parallel per round
    semaphore = asyncio.Semaphore(max(1, config.max_parallel))

    async def fire() -> StepResult:
        async with semaphore:
            return await run_step(client, scenario.action, bindings, config)

    for _ in range(scenario.repeat):
        if scenario.concurrency > 1:
            record.actions.extend(await asyncio.gather(*(fire() for _ in range(scenario.concurrency))))
        else:
            record.actions.append(await fire())

    if config.test_data is not None:
        for result in record.actions:
            record.created += config.test_data.created_by(scenario.action, result)

    if record.actions and all(a.is_error for a in record.actions):
        record.outcome = RunOutcome.ACTION_ERROR
        record.note = record.actions[0].error

    # Captures from the action: only the first attempt, since parallel copies
    # would otherwise race to bind the same name.
    if record.actions and not record.actions[0].is_error:
        _apply_saves(scenario.action, record.actions[0], bindings)
        record.bindings = dict(bindings)

    # --- probes: run even after an action error; post-failure state is evidence
    for step in scenario.expectation.probes:
        record.probes.append(await run_step(client, step, bindings, config))

    await _teardown(scenario, record, client, config)
    record.elapsed_ms = (time.perf_counter() - started) * 1000
    return record


async def _teardown(scenario: Scenario, record: ExecutionRecord, client: httpx.AsyncClient,
                    config: RunnerConfig) -> None:  # fmt: skip
    """M8-T5: the scenario's own teardown, then a delete per created resource. A failed
    teardown step is recorded and the rest still run; the run-end check reports leftovers."""
    steps = config.test_data.teardown_steps(scenario, record.created) if config.test_data else scenario.teardown
    bindings = dict(record.bindings)
    for step in steps:
        record.teardown.append(await run_step(client, step, bindings, config))


async def _verify_cleanup(records: list[ExecutionRecord], client: httpx.AsyncClient,
                          config: RunnerConfig) -> None:  # fmt: skip
    """M8-T5: every resource the run created must now answer gone (404 / 410)."""
    lifecycle = config.test_data
    if lifecycle is None:
        return
    from ecvt.test_data import writes_without_contract

    if lifecycle.contract is None:
        lifecycle.report = {"contract": False, "writes": writes_without_contract(records), "leftover": [],
                            "ok": writes_without_contract(records) == 0}  # fmt: skip
        return
    created = [(r.scenario_id, c) for r in records for c in r.created]
    deleted_ok = {(r.scenario_id, s.endpoint.split(" ", 1)[1]) for r in records for s in r.teardown
                  if s.status_code is not None and 200 <= s.status_code < 300}  # fmt: skip
    leftover, verified, deleted = [], 0, 0
    for scenario_id, item in created:
        if item["id"] is None:
            leftover.append({"scenario": scenario_id, **item, "reason": item.get("problem")})
            continue
        (_, check, rule), = lifecycle.verify_steps([item])
        delete_path = rule.step("delete", item["id"], 0).path
        deleted += (scenario_id, delete_path) in deleted_ok
        result = await run_step(client, check, {}, config)
        if result.status_code in rule.gone_status:
            verified += 1
        else:
            seen = result.status_code if result.status_code is not None else result.error
            leftover.append({"scenario": scenario_id, "create": item["create"], "id": item["id"],
                             "reason": f"{check.endpoint} answered {seen}, not {rule.gone_status}"})  # fmt: skip
    lifecycle.report = {
        "contract": True, "prefix": lifecycle.stamp_prefix, "created": len(created), "deleted": deleted,
        "verified": verified, "leftover": leftover, "ok": not leftover,
        "required": lifecycle.contract.required,
    }  # fmt: skip


async def run_scenarios(
    scenarios: list[Scenario],
    config: RunnerConfig,
    client: httpx.AsyncClient | None = None,
) -> list[ExecutionRecord]:
    """Run scenarios one after another against `config.base_url`.

    Scenarios run sequentially on purpose: they share target state, and two
    races overlapping would make either one unreadable. Parallelism inside a
    scenario comes from its own `concurrency`.
    """
    if client is not None:
        records = [await _run_or_skip(s, client, config) for s in scenarios]
        await _verify_cleanup(records, client, config)
        return records

    async with httpx.AsyncClient(
        base_url=config.base_url, timeout=config.timeout_s
    ) as owned:
        records = [await _run_or_skip(s, owned, config) for s in scenarios]
        await _verify_cleanup(records, owned, config)
        return records


async def _run_or_skip(scenario: Scenario, client: httpx.AsyncClient, config: RunnerConfig) -> ExecutionRecord:
    """With the kill switch on, a scenario is recorded as stopped and not started (M8-T4)."""
    if config.safety is not None and config.safety.stopped():
        return ExecutionRecord(scenario_id=scenario.id, category=scenario.category.value,
                               base_url=config.base_url, outcome=RunOutcome.STOPPED,
                               note=f"not run: kill switch on ({config.safety.kill_file})")  # fmt: skip
    if config.test_data is not None:
        scenario = config.test_data.stamp(scenario)
    return await run_scenario(scenario, client, config)
