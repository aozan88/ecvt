"""Run traces as OpenTelemetry spans (M4-T7, ADR 0024).

Off unless `OTEL_EXPORTER_OTLP_ENDPOINT` is set; then each `ecvt run` becomes
one trace: run → stage → scenario / model call. Model calls carry the GenAI
semantic attributes (model, tokens, cost), so any OTLP backend shows them —
the self-hosted Langfuse in `setup/langfuse/` is one, Jaeger or Tempo another.

Spans are exported once, when the run's root span ends: POSTed as OTLP/HTTP
JSON to `<endpoint>/v1/traces` (headers from `OTEL_EXPORTER_OTLP_HEADERS`) and
written to `trace.json` in the run directory. An export failure is printed,
never raised: tracing must not fail a run or change what it measures.

No OpenTelemetry SDK: the handful of spans a run makes does not need one, and
ECVT gains no dependency (ADR 0024). Prompt and response text are never put
in a span — they hold target-system output, which is untrusted (principle 4)
and may be personal data (M6).
"""

from __future__ import annotations

import json
import os
import secrets
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import unquote

ENDPOINT_ENV = "OTEL_EXPORTER_OTLP_ENDPOINT"
HEADERS_ENV = "OTEL_EXPORTER_OTLP_HEADERS"
# Groups the runs of one measurement (n_run.py sets it to its label).
SESSION_ENV = "ECVT_TRACE_SESSION"
SERVICE_NAME = "ecvt"


@dataclass
class Span:
    name: str
    trace_id: str
    span_id: str
    parent_id: str | None
    start_ns: int
    attributes: dict[str, Any] = field(default_factory=dict)
    end_ns: int | None = None
    error: str | None = None

    def set(self, **attributes: Any) -> None:
        """Add attributes; `None` values are dropped. Dots in keys are spelled `__`
        (`gen_ai__usage__input_tokens`) or passed through `set_attrs`."""
        self.set_attrs({k.replace("__", "."): v for k, v in attributes.items()})

    def set_attrs(self, attributes: dict[str, Any]) -> None:
        self.attributes.update({k: v for k, v in attributes.items() if v is not None})


class _NoSpan:
    """What `span()` yields while tracing is off: accepts and ignores attributes."""

    def set(self, **attributes: Any) -> None:
        pass

    def set_attrs(self, attributes: dict[str, Any]) -> None:
        pass


NO_SPAN = _NoSpan()
_CURRENT: ContextVar[Span | None] = ContextVar("ecvt_span", default=None)
_finished: dict[str, list[Span]] = {}  # trace_id -> ended spans, until the root ends
_lock = threading.Lock()


def enabled() -> bool:
    return bool(os.environ.get(ENDPOINT_ENV, "").strip())


@contextmanager
def span(name: str, attributes: dict[str, Any] | None = None) -> Iterator[Span | _NoSpan]:
    """A child of the current span, or a new trace's root when there is none.

    The current span lives in a ContextVar, so it follows `asyncio` tasks,
    `asyncio.to_thread` and `contextvars.copy_context().run` — the three ways a
    run fans out. The root span exports the whole trace when it ends.
    """
    if not enabled():
        yield NO_SPAN
        return
    parent = _CURRENT.get()
    current = Span(
        name=name,
        trace_id=parent.trace_id if parent else secrets.token_hex(16),
        span_id=secrets.token_hex(8),
        parent_id=parent.span_id if parent else None,
        start_ns=time.time_ns(),
    )
    current.set_attrs(attributes or {})
    if parent is None:
        current.set_attrs({"service.name": SERVICE_NAME, "session.id": os.environ.get(SESSION_ENV)})
    token = _CURRENT.set(current)
    try:
        yield current
    except BaseException as exc:
        current.error = f"{type(exc).__name__}: {exc}"[:500]
        raise
    finally:
        _CURRENT.reset(token)
        current.end_ns = time.time_ns()
        with _lock:
            _finished.setdefault(current.trace_id, []).append(current)
            spans = _finished.pop(current.trace_id) if parent is None else None
        if spans is not None:
            export(spans)


def current() -> Span | _NoSpan:
    return _CURRENT.get() or NO_SPAN


# --------------------------------------------------------------------------- export


def _value(v: Any) -> dict[str, Any]:
    if isinstance(v, bool):
        return {"boolValue": v}
    if isinstance(v, int):
        return {"intValue": str(v)}
    if isinstance(v, float):
        return {"doubleValue": v}
    if isinstance(v, (list, tuple)):
        return {"arrayValue": {"values": [_value(x) for x in v]}}
    return {"stringValue": str(v)}


def _attrs(attributes: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"key": k, "value": _value(v)} for k, v in attributes.items()]


def to_otlp(spans: list[Span]) -> dict[str, Any]:
    """OTLP/JSON `ExportTraceServiceRequest` for one trace."""
    out = []
    for s in spans:
        item: dict[str, Any] = {
            "traceId": s.trace_id,
            "spanId": s.span_id,
            "name": s.name,
            "kind": 1,  # SPAN_KIND_INTERNAL
            "startTimeUnixNano": str(s.start_ns),
            "endTimeUnixNano": str(s.end_ns or s.start_ns),
            "attributes": _attrs(s.attributes),
            "status": {"code": 2, "message": s.error} if s.error else {"code": 1},
        }
        if s.parent_id:
            item["parentSpanId"] = s.parent_id
        out.append(item)
    return {
        "resourceSpans": [{
            "resource": {"attributes": _attrs({"service.name": SERVICE_NAME})},
            "scopeSpans": [{"scope": {"name": "ecvt.tracing"}, "spans": out}],
        }]
    }  # fmt: skip


def parse_headers(raw: str) -> dict[str, str]:
    """`OTEL_EXPORTER_OTLP_HEADERS`: comma-separated `key=value`, values URL-encoded."""
    headers = {}
    for part in raw.split(","):
        key, sep, value = part.partition("=")
        if sep and key.strip():
            headers[key.strip()] = unquote(value.strip())
    return headers


def export(spans: list[Span]) -> str | None:
    """Write `trace.json` next to the run and POST the trace. Returns the error, if any."""
    payload = to_otlp(spans)
    root = next((s for s in spans if s.parent_id is None), None)
    run_dir = root.attributes.get("ecvt.run_dir") if root else None
    if run_dir:
        try:
            Path(run_dir, "trace.json").write_text(json.dumps(payload) + "\n", encoding="utf-8")
        except OSError as exc:
            print(f"      trace: could not write trace.json: {exc}")

    import httpx

    url = os.environ.get(ENDPOINT_ENV, "").strip().rstrip("/") + "/v1/traces"
    try:
        response = httpx.post(
            url,
            json=payload,
            headers=parse_headers(os.environ.get(HEADERS_ENV, "")),
            timeout=10,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        error = f"trace export to {url} failed: {exc}"
        print(f"      {error}")
        return error
    return None


def generation_attributes(
    *, model: str, usage: Any, attempt: int, stop_reason: str | None
) -> dict[str, Any]:
    """GenAI semantic-convention attributes for one model call. `usage` is an
    `ecvt.llm.Usage` holding that call alone, so its cost is that call's cost."""
    return {
        "gen_ai.system": "anthropic",
        "gen_ai.operation.name": "chat",
        "gen_ai.request.model": model,
        # OTel counts every prompt token as input, cached ones included; Anthropic
        # reports the uncached remainder only. Summed here so a backend that
        # subtracts the cache figures below gets the uncached count back.
        "gen_ai.usage.input_tokens": usage.input_tokens + usage.cache_read_tokens
        + usage.cache_write_tokens,
        "gen_ai.usage.output_tokens": usage.output_tokens,
        "gen_ai.usage.cache_read_input_tokens": usage.cache_read_tokens,
        "gen_ai.usage.cache_creation_input_tokens": usage.cache_write_tokens,
        "gen_ai.usage.cost": usage.cost_usd(),
        "gen_ai.response.finish_reasons": [stop_reason] if stop_reason else None,
        "ecvt.attempt": attempt,
        # Langfuse reads this to list the span as a generation; others ignore it.
        "langfuse.observation.type": "generation",
    }
