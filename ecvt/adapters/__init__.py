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
- `CSharpAdapter` — C# sources of an ASP.NET + MediatR system (M6-T4, ADR 0040):
  methods as `code` nodes, the operation each controller action serves, and the
  calls between methods (resolved by name, so `inferred`).
- `ScenarioAdapter` — a scenarios.jsonl: which operations and attributes each
  scenario exercises or observes.
- `TestAdapter` — the project's own tests (pytest, xUnit, Postman; M8-T8, ADR 0051):
  `test` nodes, and `tests` edges with their provenance to the operations they call.

`build_graph` runs them in that order: scenario edges end on contract nodes, so the
contract goes first. Adapters are generic; anything system-specific belongs in a
plugin (rule 5).
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from ecvt.adapters.api import APIAdapter, OperationIndex
from ecvt.adapters.config import ConfigAdapter
from ecvt.adapters.csharp import CSharpAdapter
from ecvt.adapters.docs import CHANGE_DOC, DocAdapter
from ecvt.adapters.flags import CronAdapter, FlagAdapter, runtime_config_adapters
from ecvt.adapters.scenarios import ScenarioAdapter
from ecvt.adapters.sql import SQLAdapter, link_operations
from ecvt.adapters.tests import TestAdapter
from ecvt.graph import Graph

__all__ = ["APIAdapter", "Adapter", "CSharpAdapter", "ConfigAdapter", "CronAdapter", "DocAdapter", "FlagAdapter", "OperationIndex", "SQLAdapter", "ScenarioAdapter", "TestAdapter",
           "build_graph", "graph_before"]  # fmt: skip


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
    change_documents: list[tuple[str, str | Path, str]] | None = None,
    code: list[str | Path] | None = None,
    ownership: str | Path | None = None,
    root: str | Path | None = None,
    tests: list[str | Path] | None = None,
    test_links: list | None = None,
    flags: list[str | Path] | None = None,
    schedules: list[str | Path] | None = None,
    db_objects: list[str] | None = None,
) -> Graph:
    """The graph of one target state. `root` makes source paths relative, so the
    same inputs give the same file on any machine. `change_documents` are the two
    versions of a changed decision or integration document, `(kind, path, source id)`,
    read under one name so a section is one node (ADR 0039). `code` are C# source
    folders or files (ADR 0040). `ownership` is an ownership map; `x-owner` in the
    contract and `Owner:` lines in documents are read either way (ADR 0042). `flags` and
    `schedules` are feature-flag and cron files; `db_objects` limits which views and
    routines the schema gives (a db source's `objects`, ADR 0051)."""
    from ecvt import ownership as owners  # here: ecvt.ownership imports the adapters

    graph = Graph(target=target)
    api = APIAdapter(spec, root=root)
    adapters: list[Adapter] = [api]
    if config is not None:
        adapters.append(ConfigAdapter(config, root=root))
    adapters += runtime_config_adapters(flags, schedules, root)
    if schema:
        adapters.append(SQLAdapter.from_files(schema, root=root, objects=db_objects))
    documents = [DocAdapter(p, kind=kind, root=root, index=api.index())
                 for kind, paths in (("decision", docs), ("integration", integration_docs)) for p in paths or []]
    documents += [DocAdapter(p, kind=kind, root=root, index=api.index(), name=CHANGE_DOC, source_id=sid)
                  for kind, p, sid in change_documents or []]  # fmt: skip
    adapters += documents
    if code:
        adapters.append(CSharpAdapter(code, root=root, index=api.index()))
    if scenarios is not None:
        adapters.append(ScenarioAdapter(scenarios, api.index(), root=root))
    if tests:  # the project's own tests and their links (M8-T8); inferred links come in `test_links`
        adapters.append(TestAdapter(tests, api.index(), root=root, links=test_links or ()))
    for adapter in adapters:
        adapter.emit(graph)
    if schema:
        link_operations(graph)
    owners.apply(graph, api=api, docs=documents, mapping=ownership, root=root)
    return graph


def graph_before(record, *, spec: str | Path, scenarios: str | Path | None = None,
                 ownership: str | Path | None = None, root: str | Path | None = None,
                 tests: list[str | Path] | None = None, test_links: list | None = None) -> Graph:  # fmt: skip
    """The graph a change is mapped on: the system before it (contract, settings,
    schema of the `*_before` sources, else the target's own `spec` and the
    `config.yaml` beside it), the scenarios, and a changed document's sections."""
    base = Path(root) if root is not None else Path.cwd()
    src = {s.id: base / s.path for s in record.sources}
    spec = Path(spec)
    config = src.get("config_before") or (
        spec.parent / "config.yaml" if (spec.parent / "config.yaml").exists() else None
    )
    schema = [p for sid, p in sorted(src.items()) if sid.startswith("schema_before")]
    flags = [p for sid, p in sorted(src.items()) if sid.startswith("flags_before")]
    schedules = [p for sid, p in sorted(src.items()) if sid.startswith("schedules_before")]
    documents = [
        (record.kind, src[sid], sid) for sid in ("document_before", "document_after") if sid in src
    ]
    return build_graph(spec.parent.name, spec=src.get("contract_before", spec), config=config, scenarios=scenarios,
                       schema=schema or None, change_documents=documents or None, ownership=ownership,
                       root=base, tests=tests, test_links=test_links, flags=flags or None,
                       schedules=schedules or None)  # fmt: skip
