"""Adapters turn one kind of source into nodes and edges of the domain graph
(ADR 0028, M5-T2b).

Each adapter reads its source, registers it with its sha256, and adds what the
source states — nothing inferred, so every edge it writes is `explicit`:

- `APIAdapter` — an OpenAPI 3 contract: operations, entities, their attributes.
- `ConfigAdapter` — a YAML or JSON settings file: one `config_key` per leaf value.
- `SQLAdapter` — a relational schema, from DDL or Alembic migrations applied in
  order (M6-T1): tables and columns as `entity:db.*` / `attribute:db.*`. With a
  contract beside it, `link_operations` adds the `inferred` `reads` / `writes`
  edges from operations to the tables and columns their names match (M6-T3).
- `DocAdapter` — a decision record or integration document (M6-T2a): its sections
  as `decision` nodes, and the operations, fields and settings each names as
  `inferred` edges (the only adapter whose edges are not `explicit`).
- `ScenarioAdapter` — a scenarios.jsonl: which operations and attributes each
  scenario exercises or observes.

`build_graph` runs them in that order: scenario edges end on contract nodes, so the
contract goes first. Adapters are generic; anything system-specific belongs in a
plugin (rule 5).
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from ecvt.adapters.api import APIAdapter, OperationIndex
from ecvt.adapters.config import ConfigAdapter
from ecvt.adapters.docs import DocAdapter
from ecvt.adapters.scenarios import ScenarioAdapter
from ecvt.adapters.sql import SQLAdapter, link_operations
from ecvt.graph import Graph

__all__ = ["APIAdapter", "Adapter", "ConfigAdapter", "DocAdapter", "OperationIndex", "SQLAdapter", "ScenarioAdapter",
           "build_graph"]  # fmt: skip


class Adapter(Protocol):
    """Adds one source's nodes and edges to a graph."""

    def emit(self, graph: Graph) -> None: ...


def build_graph(
    target: str,
    *,
    spec: str | Path,
    config: str | Path | None = None,
    scenarios: str | Path | None = None,
    schema: list[str | Path] | None = None,
    docs: list[str | Path] | None = None,
    integration_docs: list[str | Path] | None = None,
    root: str | Path | None = None,
) -> Graph:
    """The graph of one target state. `root` makes source paths relative, so the
    same inputs give the same file on any machine."""
    graph = Graph(target=target)
    api = APIAdapter(spec, root=root)
    adapters: list[Adapter] = [api]
    if config is not None:
        adapters.append(ConfigAdapter(config, root=root))
    if schema:
        adapters.append(SQLAdapter.from_files(schema, root=root))
    for kind, paths in (("decision", docs), ("integration", integration_docs)):
        adapters += [DocAdapter(p, kind=kind, root=root, index=api.index()) for p in paths or []]
    if scenarios is not None:
        adapters.append(ScenarioAdapter(scenarios, api.index(), root=root))
    for adapter in adapters:
        adapter.emit(graph)
    if schema:
        link_operations(graph)
    return graph
