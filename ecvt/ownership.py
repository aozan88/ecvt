"""Who owns a part of the system (ADR 0042, M7-T3a).

Two optional node attributes, `owner` and `department`. Each is a list, because a
part can have more than one, and every value says where it came from and how sure it
is:

    "owner": [{"value": "payments-team", "confidence": "explicit",
               "evidence": [{"source": "contract", "pointer": "/paths/~1transfers/post/x-owner"}]}]

The sources, all `explicit`:
- an ownership map (`ownership.map` in the settings, or `ecvt graph --ownership`): a
  YAML file of `entries`, each `nodes` (node id patterns, `fnmatch`) with an `owner`
  and/or `department`. Written by hand; for a private target it stays private.
- the contract: `x-owner` / `x-department` on an operation, its path item, or a
  component schema (the entity; a property's are not read);
- a document: an `Owner:` / `Department:` line owns its section; one before the first
  heading owns every section of the document.

And one `inferred`: an attribute with no value of its own takes its entity's, through
`has_attribute`, with `via` naming the entity. Nothing else is inferred, and a model
never writes these fields (a02 does not produce them).

A separate pass after the adapters, and `ecvt change` skips the two extensions: a
new owner is never a change to the system.
"""

from __future__ import annotations

import fnmatch
import re
import warnings
from pathlib import Path
from typing import Any

import yaml

from ecvt.adapters.api import METHODS, APIAdapter
from ecvt.adapters.docs import DocAdapter, section_id, sections
from ecvt.graph import CONFIDENCE, Evidence, Graph, GraphError, Source, pointer

FIELDS = ("owner", "department")
MAP_SOURCE = "ownership_map"
_LINE = re.compile(r"^\s*(?:[-*]\s+)?\**(owner|department)s?\**\s*:\**\s*(.+?)\s*$", re.IGNORECASE)


def values(node_attrs: dict[str, Any], field: str) -> list[str]:
    """The plain values of one field, e.g. for a report."""
    return [v["value"] for v in node_attrs.get(field) or []]


def add_value(graph: Graph, nid: str, field: str, value: str, evidence: list[Evidence],
              confidence: str = "explicit", via: str | None = None) -> None:  # fmt: skip
    """One value on one node; the same value again merges evidence and keeps the
    stronger confidence."""
    if field not in FIELDS:
        raise GraphError(f"unknown ownership field {field!r}")
    if confidence not in CONFIDENCE:
        raise GraphError(f"unknown confidence {confidence!r}")
    for ev in evidence:
        if ev.source not in graph.sources:
            raise GraphError(f"evidence names unknown source {ev.source!r}")
    items = graph.nodes[nid].attrs.setdefault(field, [])
    known = next((v for v in items if v["value"] == value), None)
    if known is None:
        known = {"value": value, "confidence": confidence, "evidence": []}
        items.append(known)
    elif CONFIDENCE.index(confidence) < CONFIDENCE.index(known["confidence"]):
        known["confidence"] = confidence
        known.pop("via", None)
    if via is not None and known["confidence"] == confidence and confidence != "explicit":
        known["via"] = via
    merged = {Evidence(**e) for e in known["evidence"]} | set(evidence)
    known["evidence"] = [e.as_dict() for e in sorted(merged)]
    items.sort(key=lambda v: v["value"])


def _names(raw: Any, where: str) -> list[str]:
    """A value or a list of them, each a non-empty string."""
    items = raw if isinstance(raw, list) else [raw]
    if not items or not all(isinstance(x, str) and x.strip() for x in items):
        raise GraphError(f"{where}: an owner or department is a name or a list of names, not {raw!r}")
    return [x.strip() for x in items]


# ------------------------------------------------------------------ sources


def from_contract(graph: Graph, api: APIAdapter) -> None:
    """`x-owner` / `x-department` on operations, path items and component schemas."""
    spec, src = api.spec, api.source_id
    for name, raw in sorted(((spec.get("components") or {}).get("schemas") or {}).items()):
        if isinstance(raw, dict) and f"entity:{name}" in graph.nodes:
            _extensions(graph, f"entity:{name}", raw, src, ("components", "schemas", name))
    for path, item in sorted((spec.get("paths") or {}).items()):
        if not isinstance(item, dict):
            continue
        for method in METHODS:
            nid = f"operation:{method.upper()} {path}"
            if isinstance(item.get(method), dict) and nid in graph.nodes:
                _extensions(graph, nid, item, src, ("paths", path))
                _extensions(graph, nid, item[method], src, ("paths", path, method))


def _extensions(graph: Graph, nid: str, raw: dict, src: str, at: tuple) -> None:
    for field in FIELDS:
        if (value := raw.get(f"x-{field}")) is not None:
            ptr = pointer(*at, f"x-{field}")
            for name in _names(value, ptr):
                add_value(graph, nid, field, name, [Evidence(src, ptr)])


def from_document(graph: Graph, doc: DocAdapter) -> None:
    """`Owner:` / `Department:` lines: the section's, or the whole document's."""
    secs = sections(doc.text, doc.path.stem)
    found: list[tuple[str, str, int, str]] = []  # (section slug, field, line, value)
    for sec in secs:
        for n, line in sec.lines:
            if m := _LINE.match(line):
                found += [(sec.slug, m.group(1).lower(), n, v) for v in re.split(r"\s*[,;]\s*", m.group(2)) if v]
    for slug_, field, n, value in found:
        owned = [s for s in secs if s.slug == slug_ or not slug_]  # before any heading: all
        for sec in owned:
            sid = section_id(sec.slug, doc.name)
            for nid in (f"decision:{sid}", f"rule:{sid}"):
                if nid in graph.nodes:
                    add_value(graph, nid, field, value, [Evidence(doc.source_id, pointer("lines", n))])


def from_map(graph: Graph, path: str | Path, root: str | Path | None = None) -> list[str]:
    """The ownership map's entries; returns the patterns that matched no node."""
    path = Path(path)
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        raise GraphError(f"{path}: an ownership map is a mapping with a list of `entries`")
    graph.add_source(Source.of_file(MAP_SOURCE, "ownership", path, root))
    unmatched = []
    for i, entry in enumerate(entries):
        where = f"{path}: entries[{i}]"
        if not isinstance(entry, dict) or not entry.get("nodes") or not any(f in entry for f in FIELDS):
            raise GraphError(f"{where} needs `nodes` and an `owner` or `department`")
        patterns = _names(entry["nodes"], f"{where}.nodes")
        hits = set()
        for pattern in patterns:
            matched = fnmatch.filter(graph.nodes, pattern)
            unmatched += [] if matched else [pattern]
            hits.update(matched)
        for field in FIELDS:
            if field in entry:
                for name in _names(entry[field], f"{where}.{field}"):
                    for nid in sorted(hits):
                        add_value(graph, nid, field, name, [Evidence(MAP_SOURCE, pointer("entries", i, field))])
    return unmatched


def inherit(graph: Graph) -> None:
    """An attribute without its own value takes its entity's, `inferred`."""
    for edge in sorted(graph.edges.values(), key=lambda e: e.key):
        if edge.type != "has_attribute":
            continue
        own, entity = graph.nodes[edge.target].attrs, graph.nodes[edge.source].attrs
        for field in FIELDS:
            if own.get(field):
                continue
            for v in [v for v in entity.get(field) or [] if v["confidence"] == "explicit"]:
                evidence = [Evidence(**e) for e in v["evidence"]] + list(edge.evidence)
                add_value(graph, edge.target, field, v["value"], evidence, "inferred", via=edge.source)


def apply(graph: Graph, *, api: APIAdapter, docs: list[DocAdapter] = (), mapping: str | Path | None = None,
          root: str | Path | None = None) -> None:  # fmt: skip
    """All sources, then inheritance. A map pattern that matches no node is a warning,
    not an error: the map outlives operations a change removes."""
    from_contract(graph, api)
    for doc in docs:
        from_document(graph, doc)
    for pattern in from_map(graph, mapping, root) if mapping is not None else []:
        warnings.warn(f"ownership map: {pattern!r} matches no node", stacklevel=2)
    inherit(graph)
