"""Scenario Generator, delta mode (M5-T5): new edge cases for what a change touched,
and only for that.

Input: the system's API surface after the change, the change (document and typed
diff, M5-T3), the router's `delta_focus` (M5-T4a), and the existing set with the
impact answer (M5-T4) — so the model sees what is already covered and which
scenarios no longer hold. Output: a delta ScenarioSet (`delta_of` = the change id),
ids `<change>-nNN`, with traces.

Same system prompt and tool as a full generation, so the cached prefix and the wire
format are unchanged; only the user turn differs. Code checks what the prompt asks:
the count, and that every scenario touches a focus element — an operation or
attribute named in the focus, or one the impact mapper linked a focused setting or
rule to. There is no per-category quota and no race/replay requirement: the change
decides which categories matter.

It never sees the benchmark's labelled answers or its labelled new cases.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from agents.a03_scenario_generator.agent import (
    DEFAULT_MAX_ATTEMPTS,
    MAX_OUTPUT_TOKENS,
    TOOL_NAME,
    build_tool,
    load_system_prompt,
)
from ecvt.adapters.api import APIAdapter
from ecvt.adapters.scenarios import compute_traces, with_traces
from ecvt.changes import ChangeRecord
from ecvt.graph import Graph
from ecvt.impact import ImpactRecord
from ecvt.llm import DEFAULT_SUBAGENT_MODEL, StructuredResult, structured_call
from ecvt.openapi_reader import read_openapi
from ecvt.schema import Scenario, ScenarioSet, ScenarioSetDraft, Traces, from_wire
from ecvt.untrusted import data_rule, fence

DOC_RULE = data_rule("change_document", "the change as it was communicated")

DEFAULT_DELTA_COUNT = 6
MIN_DELTA_COUNT = 1
MAX_DELTA_COUNT = 20


def _on_contract(nid: str) -> bool:
    """An operation or attribute a request can show: not a database column or table."""
    kind, _, name = nid.partition(":")
    return kind in ("operation", "attribute") and not name.startswith("db.")


def focus_names(focus: list[str], impact: ImpactRecord) -> set[str]:
    """Graph node names a delta scenario may touch to count as on focus: the focused
    operations and attributes, and what the impact mapper linked a focused setting or
    rule to. A database column or table is on no request, so it stands for the
    operations and fields the walk crossed to reach it (M6-T1's `reads` / `writes`).
    Empty when nothing in the focus is on the contract (an unlinked setting): then the
    check is skipped, since no request could show it."""
    names = {e.split(":", 1)[1] for e in focus if _on_contract(e)}
    for edge in impact.inferred_edges:
        if edge["from"] in focus and _on_contract(edge["to"]):
            names.add(edge["to"].split(":", 1)[1])
    stored = {e for e in focus if e.partition(":")[2].startswith("db.")}
    for s in impact.scenarios:
        if s.path and s.path[-1]["to"] in stored:
            names |= {n.split(":", 1)[1] for e in s.path for n in (e["from"], e["to"]) if _on_contract(n)}
    return names


def callable_names(focus: list[str], impact: ImpactRecord, contract: Graph) -> set[str]:
    """The focus names a request can still reach: those on the contract after the change.
    A removed operation or field stays in the focus as what changed, but no request can
    call it, and the trace check reads the contract after (c2 failed 9 of 10 on this)."""
    on_contract = {nid.split(":", 1)[1] for nid in contract.nodes}
    return focus_names(focus, impact) & on_contract


def _after(spec_path: str | Path) -> Graph:
    contract = Graph("after")
    APIAdapter(spec_path).emit(contract)
    return contract


def _touches(scenario: Scenario, names: set[str]) -> bool:
    t = scenario.traces
    return t is not None and bool(names & set(t.endpoints + t.fields + t.entities))


def _render_focus(focus: list[str], record: ChangeRecord, impact: ImpactRecord, contract: Graph) -> str:
    items = {i.element: i for i in record.items}
    lines = []
    for element in focus:
        bits = []
        node = contract.nodes.get(element)
        if node is not None:
            a = node.attrs
            bits += [b for b in (a.get("type"), "required" if a.get("required") else None, a.get("summary")) if b]
        if element in items:
            i = items[element]
            bits.append(f"{i.change}: {json.dumps(i.before)} -> {json.dumps(i.after)}")
        if element.startswith("rule:"):
            bits.append(f"the rule this change states: {record.title}")
        linked = [e["to"] for e in impact.inferred_edges if e["from"] == element]
        if linked:
            bits.append("acts on " + ", ".join(linked))
        lines.append(f"- {element}" + (f" ({'; '.join(bits)})" if bits else ""))
    return "\n".join(lines)


def build_delta_prompt(
    *, target: str, spec_path: str | Path, record: ChangeRecord, impact: ImpactRecord,
    existing: list[Scenario], focus: list[str], count: int,
) -> str:  # fmt: skip
    digest = read_openapi(spec_path)
    contract = _after(spec_path)
    names = callable_names(focus, impact, contract)
    labels = {s.id: s for s in impact.scenarios}
    index = APIAdapter(spec_path).index()
    covered, replaced = [], []
    for s in existing:
        entry = labels.get(s.id)
        if entry is not None and entry.label == "invalidated":
            replaced.append(f"- {s.id} [{s.category.value}] {s.title} — no longer holds: {entry.reason}")
        elif names and _touches(s.model_copy(update={"traces": compute_traces(s, index)}), names):
            covered.append(f"- {s.id} [{s.category.value}] {s.title}")
    diff = "\n".join(f"- {i.change} {i.element}: {json.dumps(i.before)} -> {json.dumps(i.after)}"
                     for i in record.items) or "(none: the document is the whole change)"  # fmt: skip
    return (
        f"Target system: {target}\n\n"
        "The system has just changed. Below is its API surface after the change, the "
        "change as it was communicated, and what the existing test set already covers. "
        "There is no bug list. " + DOC_RULE + "\n\n"
        + fence("api_surface", digest.render()) + "\n\n"  # M8-T6
        + fence("change_document", record.document, title=record.title, kind=record.kind) + "\n\n"
        f"<typed_diff>\n{diff}\n</typed_diff>\n\n"
        f"<focus>\n{_render_focus(focus, record, impact, contract)}\n</focus>\n\n"
        "<existing_coverage>\nStill valid and already touching the focus — do not repeat them:\n"
        + ("\n".join(covered) or "(none)")
        + "\n\nNo longer valid as written — replace them where the behaviour still deserves a test:\n"
        + ("\n".join(replaced) or "(none)")
        + "\n</existing_coverage>\n\n"
        f"Write exactly {count} new scenarios for this change only: the edge cases it "
        "introduces — its new boundaries, the combinations it opens, what it promises and "
        "how that promise could be broken. Every scenario must exercise the focus through "
        "the API: call a focused operation or send a focused field"
        + (f" (one of: {', '.join(sorted(names))})" if names else "")
        + ". Choose whichever categories fit; there is no quota. Every scenario must be "
        "runnable exactly as written against the API above: create the state it needs "
        "in `setup` and reference captured values with {placeholders}.\n\n"
        f"Call {TOOL_NAME} with the result."
    )


def _make_delta_validator(count: int, names: set[str], spec_path: str | Path) -> Any:
    index = APIAdapter(spec_path).index()

    def validate(data: dict[str, Any]) -> ScenarioSetDraft:
        draft = ScenarioSetDraft.model_validate(from_wire(data))
        problems = []
        if len(draft.scenarios) != count:
            problems.append(f"write exactly {count} scenarios, not {len(draft.scenarios)}")
        if names:
            off = [s.id for s in draft.scenarios if not _touches(
                s.to_scenario().model_copy(update={"traces": compute_traces(s.to_scenario(), index)}), names)]
            if off:
                problems.append(f"{', '.join(off)} touch(es) nothing in the focus; each scenario must "
                                f"call or send one of: {', '.join(sorted(names))}")  # fmt: skip
        if problems:
            raise ValueError("; ".join(problems))
        return draft

    return validate


def generate_delta(
    *,
    spec_path: str | Path,
    target: str,
    record: ChangeRecord,
    impact: ImpactRecord,
    existing: list[Scenario],
    focus: list[str],
    count: int = DEFAULT_DELTA_COUNT,
    client: Any | None = None,
    model: str = DEFAULT_SUBAGENT_MODEL,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
) -> tuple[ScenarioSet, StructuredResult]:
    """New scenarios for one change. `spec_path` is the contract after the change."""
    if not MIN_DELTA_COUNT <= count <= MAX_DELTA_COUNT:
        raise ValueError(f"count must be {MIN_DELTA_COUNT}–{MAX_DELTA_COUNT}, got {count}")
    if not focus:
        raise ValueError("a delta needs at least one focus element (route.json delta_focus)")
    names = callable_names(focus, impact, _after(spec_path))
    result = structured_call(
        system=load_system_prompt(),
        user=build_delta_prompt(target=target, spec_path=spec_path, record=record, impact=impact,
                                existing=existing, focus=focus, count=count),
        tool=build_tool(), validate=_make_delta_validator(count, names, spec_path),
        client=client, model=model, max_tokens=MAX_OUTPUT_TOKENS, max_attempts=max_attempts,
    )  # fmt: skip
    draft = ScenarioSetDraft.model_validate(from_wire(result.data))
    scenarios = [
        s.to_scenario().model_copy(update={"id": f"{record.id}-n{i:02d}"})
        for i, s in enumerate(draft.scenarios, start=1)
    ]
    delta = ScenarioSet(
        target=target, spec_title=read_openapi(spec_path).title, model=model, delta_of=record.id,
        scenarios=with_traces(scenarios, APIAdapter(spec_path).index())
        + removed_operation_scenarios(record, impact, existing),
    )  # fmt: skip
    return delta, result


_PLACEHOLDER = re.compile(r"\{([^}]+)\}")


def _same_route(path: str, template: str) -> bool:
    a, b = path.split("?", 1)[0].strip("/").split("/"), template.strip("/").split("/")
    return len(a) == len(b) and all(x == y or (x.startswith("{") and y.startswith("{")) for x, y in zip(a, b))


def removed_operation_scenarios(record: ChangeRecord, impact: ImpactRecord, existing: list[Scenario]) -> list[Scenario]:
    """One "no longer served" case per removed operation, written by code (M7-T0b).

    The model cannot call a removed operation (#117: names are checked against the
    contract after the change), yet "the old path is gone" is a case the change calls
    for (c2's labelled c2-n4). The request is taken from an invalidated scenario that
    calls it, with that scenario's setup, so its path parameters are real values and a
    404 means the route is gone, not a missing record. None when no such scenario has
    it. Outside the model's count; no model call."""
    invalidated = {s.id for s in impact.scenarios if s.label == "invalidated"}
    out: list[Scenario] = []
    removed = [i.element.split(":", 1)[1] for i in record.items
               if i.change == "removed" and (i.element or "").startswith("operation:")]  # fmt: skip
    for name in removed:
        method, template = name.split(" ", 1)
        found = next(((s, step) for s in sorted(existing, key=lambda s: s.id) if s.id in invalidated
                      for step in (*s.setup, s.action, *s.expectation.probes)
                      if step.method.value == method and _same_route(step.path, template)
                      and set(_PLACEHOLDER.findall(step.path)) <= {k for st in s.setup for k in (st.save or {})}),
                     None)  # fmt: skip
        if found is None:
            continue
        source, step = found
        data = source.model_dump(mode="json", exclude={"traces"})
        data.update(
            id=f"{record.id}-r{len(out) + 1:02d}", category="negative", severity="medium", repeat=1, concurrency=1,
            title=f"Removed {name} is no longer served",
            rationale=f"The change removes {name}; the old path must not answer as before. "
                      f"Request and setup from {source.id}.",
            action={**step.model_dump(mode="json", exclude={"save"}), "name": "call_removed"},
            expectation={"expected_status": [404, 405, 410],
                         "expected_behavior": f"{name} is not served after the change.",
                         "invariants": [], "probes": []},
        )  # fmt: skip
        out.append(Scenario.model_validate(data).model_copy(update={"traces": Traces(endpoints=[name])}))
    return out
