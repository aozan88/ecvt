"""ScenarioAdapter: which parts of the contract each scenario depends on (M5-T2b),
and the `traces` a03 attaches to each scenario it writes (M5-T2).

Both come from the scenario's steps, matched to the contract by code — no model
call, so a03's wire output and the judge's input are unchanged (ADR 0025):

- setup and action steps `exercises` the operation they call and the attributes
  they send a value for (body properties, query, path and header parameters);
- probes `observes` the operation they read.

Evidence points into the scenarios file: the first token is the 0-based line of the
JSONL, the rest a pointer into that scenario (`/10/action/body/amount`).
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from ecvt.adapters.api import OperationIndex
from ecvt.graph import Evidence, Graph, Source, pointer
from ecvt.schema import HttpStep, Scenario, Traces

SOURCE_ID = "scenarios"


def _step_links(op_index: OperationIndex, step: HttpStep, at: tuple) -> Iterator[tuple[str, str, tuple]]:
    """(node type, node name, pointer tokens) for what one step touches."""
    op = op_index.match(step.method.value, step.path)
    if op is None:
        return
    yield "operation", op.name, at
    for key in sorted(step.body or {}):
        if key in op.body_fields:
            yield "attribute", op.body_fields[key], (*at, "body", key)
    for key in sorted(step.query or {}):
        if ("query", key) in op.params:
            yield "attribute", op.params[("query", key)], (*at, "query", key)
    headers = {k.lower(): k for k in step.headers or {}}
    for (loc, name), attr in sorted(op.params.items()):
        if loc == "path":
            yield "attribute", attr, (*at, "path")
        elif loc == "header" and name.lower() in headers:
            yield "attribute", attr, (*at, "headers", headers[name.lower()])


def scenario_links(scenario: Scenario, op_index: OperationIndex) -> Iterator[tuple[str, str, str, tuple]]:
    """(edge type, node type, node name, pointer tokens) for every link of a scenario."""
    for j, step in enumerate(scenario.setup):
        for link in _step_links(op_index, step, ("setup", j)):
            yield ("exercises", *link)
    for link in _step_links(op_index, scenario.action, ("action",)):
        yield ("exercises", *link)
    for j, step in enumerate(scenario.expectation.probes):
        op = op_index.match(step.method.value, step.path)
        if op is not None:
            yield "observes", "operation", op.name, ("expectation", "probes", j)


def unmatched_steps(scenario: Scenario, op_index: OperationIndex) -> list[str]:
    steps = [*scenario.setup, scenario.action, *scenario.expectation.probes]
    return sorted({s.endpoint for s in steps if op_index.match(s.method.value, s.path) is None})


def compute_traces(scenario: Scenario, op_index: OperationIndex) -> Traces:
    """The contract elements a scenario touches, by graph node name. `rules`,
    `workflows` and `integrations` stay empty until a source states them (M5-T4, M6)."""
    endpoints, entities, fields = set(), set(), set()
    for _edge, node_type, name, _at in scenario_links(scenario, op_index):
        if node_type == "operation":
            endpoints.add(name)
        else:
            fields.add(name)
    for step in [*scenario.setup, scenario.action]:
        op = op_index.match(step.method.value, step.path)
        if op is not None and op.body_entity and step.body is not None:
            entities.add(op.body_entity)
    return Traces(endpoints=sorted(endpoints), entities=sorted(entities), fields=sorted(fields))


def with_traces(scenarios: list[Scenario], op_index: OperationIndex) -> list[Scenario]:
    return [s.model_copy(update={"traces": compute_traces(s, op_index)}) for s in scenarios]


class ScenarioAdapter:
    def __init__(
        self, path: str | Path, op_index: OperationIndex, *, root: str | Path | None = None,
        source_id: str = SOURCE_ID,
    ):  # fmt: skip
        self.path = Path(path)
        self.op_index = op_index
        self.root = root
        self.source_id = source_id

    def _scenarios(self) -> Iterator[tuple[int, Scenario]]:
        for line_no, line in enumerate(self.path.read_text(encoding="utf-8").splitlines()):
            if line.strip():
                yield line_no, Scenario.model_validate_json(line)

    def emit(self, graph: Graph) -> None:
        src = self.source_id
        graph.add_source(Source.of_file(src, "scenarios", self.path, self.root))
        for line_no, scenario in self._scenarios():
            sid = graph.add_node(
                "scenario", scenario.id, source=src, pointer=pointer(line_no), title=scenario.title,
                category=scenario.category.value, severity=scenario.severity.value,
                unmatched=unmatched_steps(scenario, self.op_index) or None,
            )  # fmt: skip
            for edge, node_type, name, at in scenario_links(scenario, self.op_index):
                target = f"{node_type}:{name}"
                if target in graph.nodes:
                    graph.add_edge(sid, target, edge, Evidence(src, pointer(line_no, *at)))
