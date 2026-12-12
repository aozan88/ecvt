"""The Canonical Domain Graph (ADR 0028): what a target is made of, and which
scenarios depend on which part of it.

One graph per target state, written to `graph.json` and read back by code. Nodes
have ids derived from their source (`operation:POST /transfers`,
`attribute:TransferIn.amount`, `scenario:fz-11`), so two builds of the same inputs
are byte-identical and a change's before and after graphs can be compared. Every
edge carries evidence — a source and a JSON Pointer into it — and a confidence.

Adapters (`ecvt.adapters`) emit nodes and edges from their sources; this module
holds them, validates them, writes them and walks them. Plain Python:
no graph database and no graph library (ADR 0028).
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# 1.1: `code` nodes, `calls` edges (ADR 0040); 1.2: `owner` / `department` (ADR 0042);
# 1.3: `test`, `procedure`, `view` nodes, `tests` edges, edge `attrs` (ADR 0051)
SCHEMA_VERSION = "1.3"

NODE_TYPES = frozenset({
    "entity", "attribute", "rule", "operation", "workflow", "config_key", "decision", "scenario", "code",
    "test", "procedure", "view",
})  # fmt: skip
EDGE_TYPES = frozenset({
    "has_attribute", "accepts", "returns", "reads", "writes", "constrains", "governs",
    "decides", "step_of", "calls", "exercises", "observes", "asserts", "tests",
})  # fmt: skip
SCENARIO_EDGES = frozenset({"exercises", "observes", "asserts"})
# Who depends on whom: for most edges the source depends on the target (a scenario on
# the operation it exercises, an operation on the attribute it accepts). For these
# the target depends on the source: a setting governs an operation, a rule constrains
# an attribute, a decision decides a rule.
CONTROL_EDGES = frozenset({"constrains", "governs", "decides"})
CONFIDENCE = ("explicit", "inferred", "validated", "unknown")  # weakest last


class GraphError(ValueError):
    """A node, edge or file that breaks the schema."""


def node_id(type_: str, name: str) -> str:
    if type_ not in NODE_TYPES:
        raise GraphError(f"unknown node type {type_!r}")
    return f"{type_}:{name}"


def escape_pointer(token: str) -> str:
    """One JSON Pointer reference token (RFC 6901)."""
    return token.replace("~", "~0").replace("/", "~1")


def pointer(*tokens: str | int) -> str:
    return "".join("/" + escape_pointer(str(t)) for t in tokens)


@dataclass(frozen=True, order=True)
class Evidence:
    source: str  # a `Source.id` of the same graph
    pointer: str  # JSON Pointer into that source ("" = the whole document)

    def as_dict(self) -> dict[str, str]:
        return {"source": self.source, "pointer": self.pointer}


@dataclass(frozen=True)
class Source:
    id: str
    kind: str  # openapi | config | scenarios | ...
    path: str
    sha256: str

    @classmethod
    def of_file(cls, id_: str, kind: str, path: str | Path, root: str | Path | None = None) -> Source:
        path = Path(path)
        shown = path
        if root is not None and path.resolve().is_relative_to(Path(root).resolve()):
            shown = path.resolve().relative_to(Path(root).resolve())
        return cls(id_, kind, shown.as_posix(), hashlib.sha256(path.read_bytes()).hexdigest())


@dataclass
class Node:
    id: str
    type: str
    name: str
    attrs: dict[str, Any] = field(default_factory=dict)


@dataclass
class Edge:
    source: str  # node id the edge leaves ("from" in the file)
    target: str  # node id it reaches ("to")
    type: str
    confidence: str
    evidence: list[Evidence]
    attrs: dict[str, Any] = field(default_factory=dict)  # 1.3: e.g. a `tests` link's mapping_method

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.source, self.target, self.type)


@dataclass
class Graph:
    target: str
    sources: dict[str, Source] = field(default_factory=dict)
    nodes: dict[str, Node] = field(default_factory=dict)
    edges: dict[tuple[str, str, str], Edge] = field(default_factory=dict)

    # ------------------------------------------------------------------ building

    def add_source(self, source: Source) -> None:
        known = self.sources.get(source.id)
        if known and known != source:
            raise GraphError(f"source id {source.id!r} names two different inputs")
        self.sources[source.id] = source

    def add_node(self, type_: str, name: str, **attrs: Any) -> str:
        """Add a node, or merge attributes into the one with the same id."""
        nid = node_id(type_, name)
        node = self.nodes.setdefault(nid, Node(nid, type_, name))
        node.attrs.update({k: v for k, v in attrs.items() if v is not None})
        return nid

    def add_edge(
        self, source: str, target: str, type_: str, evidence: Evidence | Iterable[Evidence],
        confidence: str = "explicit", **attrs: Any,
    ) -> None:  # fmt: skip
        """Add an edge; the same (from, to, type) again merges evidence and keeps the
        stronger confidence. Both ends must exist and the evidence must be traceable."""
        if type_ not in EDGE_TYPES:
            raise GraphError(f"unknown edge type {type_!r}")
        if confidence not in CONFIDENCE:
            raise GraphError(f"unknown confidence {confidence!r}")
        for end in (source, target):
            if end not in self.nodes:
                raise GraphError(f"edge {source} -{type_}-> {target}: no node {end!r}")
        if type_ in SCENARIO_EDGES and self.nodes[source].type != "scenario":
            raise GraphError(f"{type_} edges leave a scenario, not {source!r}")
        if type_ == "tests" and self.nodes[source].type != "test":
            raise GraphError(f"tests edges leave a test, not {source!r}")
        items = [evidence] if isinstance(evidence, Evidence) else list(evidence)
        if not items:
            raise GraphError(f"edge {source} -{type_}-> {target} has no evidence")
        for ev in items:
            if ev.source not in self.sources:
                raise GraphError(f"evidence names unknown source {ev.source!r}")
        key = (source, target, type_)
        if key in self.edges:
            edge = self.edges[key]
            edge.evidence = sorted(set(edge.evidence) | set(items))
            given = {k: v for k, v in attrs.items() if v is not None}
            if CONFIDENCE.index(confidence) < CONFIDENCE.index(edge.confidence):
                edge.confidence = confidence
                edge.attrs.update(given)  # the stronger link's provenance wins
            else:
                edge.attrs = {**given, **edge.attrs}
        else:
            self.edges[key] = Edge(source, target, type_, confidence, sorted(set(items)),
                                   {k: v for k, v in attrs.items() if v is not None})  # fmt: skip

    # ------------------------------------------------------------------ reading

    def edges_into(self, nid: str) -> list[Edge]:
        return sorted((e for e in self.edges.values() if e.target == nid), key=lambda e: e.key)

    def edges_from(self, nid: str) -> list[Edge]:
        return sorted((e for e in self.edges.values() if e.source == nid), key=lambda e: e.key)

    def dependents(self, start: Iterable[str]) -> dict[str, list[Edge]]:
        """Every node that depends on one of `start`, directly or through others, with
        the path of edges from it to a start node — the walk an impact answer is made
        of. Edges are followed against their direction, except `CONTROL_EDGES`, which
        are followed with it. Breadth-first, so each path is a shortest one; ties
        resolve by sorted edge key."""
        dependents: dict[str, list[tuple[str, Edge]]] = defaultdict(list)
        for e in sorted(self.edges.values(), key=lambda e: e.key):
            if e.type in CONTROL_EDGES:
                dependents[e.source].append((e.target, e))
            else:
                dependents[e.target].append((e.source, e))
        paths: dict[str, list[Edge]] = {s: [] for s in start if s in self.nodes}
        frontier = sorted(paths)
        while frontier:
            nxt = []
            for nid in frontier:
                for dep, e in dependents.get(nid, []):
                    if dep not in paths:
                        paths[dep] = [e, *paths[nid]]
                        nxt.append(dep)
            frontier = sorted(nxt)
        return {n: p for n, p in paths.items() if p}

    # ------------------------------------------------------------------ file

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "target": self.target,
            "sources": [vars(s) for s in sorted(self.sources.values(), key=lambda s: s.id)],
            "nodes": [
                {"id": n.id, "type": n.type, "name": n.name, "attrs": n.attrs}
                for n in sorted(self.nodes.values(), key=lambda n: n.id)
            ],
            "edges": [
                {"from": e.source, "to": e.target, "type": e.type, "confidence": e.confidence,
                 "evidence": [ev.as_dict() for ev in e.evidence], **({"attrs": e.attrs} if e.attrs else {})}
                for e in sorted(self.edges.values(), key=lambda e: e.key)
            ],
        }  # fmt: skip

    def write(self, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(self.to_dict(), indent=1, sort_keys=True, ensure_ascii=False)
        path.write_text(text + "\n", encoding="utf-8")
        return path

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Graph:
        version = str(data.get("schema_version", ""))
        if version.split(".")[0] != SCHEMA_VERSION.split(".")[0]:
            raise GraphError(f"graph schema {version!r} is not readable by {SCHEMA_VERSION}")
        graph = cls(target=data["target"])
        for s in data["sources"]:
            graph.add_source(Source(**s))
        for n in data["nodes"]:
            nid = graph.add_node(n["type"], n["name"])
            if nid != n["id"]:
                raise GraphError(f"node id {n['id']!r} does not match its type and name")
            graph.nodes[nid].attrs.update(n.get("attrs", {}))  # as written, nulls included
        for e in data["edges"]:
            graph.add_edge(e["from"], e["to"], e["type"],
                           [Evidence(**ev) for ev in e["evidence"]], e["confidence"], **e.get("attrs", {}))  # fmt: skip
        return graph

    @classmethod
    def read(cls, path: str | Path) -> Graph:
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = defaultdict(int)
        for n in self.nodes.values():
            out[n.type] += 1
        return dict(sorted(out.items()))
