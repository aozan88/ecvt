"""Change ingestion (M5-T3, ADR 0027): a change as a typed record of what it touches.

A change is a folder with `change.yaml` (its document, and the contract or settings
file before and after). This module diffs the two by code — no model, no external
tool — and writes one item per changed graph element:

| kind     | change                             | element                              |
|----------|------------------------------------|--------------------------------------|
| `api`    | `added` / `removed`                | operation, entity or attribute       |
| `api`    | `type` / `required` / `enum`       | attribute (schema field or parameter)|
| `config` | `added` / `removed` / `value`      | config key                           |
| either   | `unsupported`                      | nearest enclosing element, if any    |

`element` is a node id of the domain graph (ADR 0028), so the impact mapper (M5-T4)
starts its walk from it. Both sides are read through the same adapters that build
the graph, so the diff and the graph cannot disagree on names.

Nothing is dropped silently: every difference between the two documents that no
typed item explains — a summary, a response code, a constraint, a default — becomes
an `unsupported` item with its JSON Pointer. A change with neither contract nor
settings (a business rule) gets no items; its document is all there is, and reading
it is the model's part of M5-T4.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from ecvt.adapters.api import APIAdapter
from ecvt.adapters.config import ConfigAdapter
from ecvt.graph import Graph, Node, Source, pointer

SCHEMA_VERSION = "1.0"
ChangeKind = Literal["api", "config", "business_rule"]
ItemChange = Literal["added", "removed", "type", "required", "enum", "value", "unsupported"]
TYPED = ("type", "required", "enum")  # attribute properties ADR 0027 models


class ChangeItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["api", "config"]
    element: str | None = Field(description="Graph node id; for `unsupported`, the nearest one.")
    change: ItemChange
    before: Any = None
    after: Any = None
    pointer: str = Field(description="JSON Pointer into the after document, or the before one.")


class ChangeSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str  # contract_before | contract_after | config_before | config_after
    path: str
    sha256: str


class ChangeRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = SCHEMA_VERSION
    id: str
    kind: ChangeKind
    title: str
    document: str
    diffed: list[Literal["contract", "config"]] = Field(default_factory=list)
    sources: list[ChangeSource] = Field(default_factory=list)
    items: list[ChangeItem] = Field(default_factory=list)

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for item in self.items:
            out[item.change] = out.get(item.change, 0) + 1
        return dict(sorted(out.items()))

    def write(self, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(self.model_dump(mode="json"), indent=1, sort_keys=True, ensure_ascii=False)
        path.write_text(text + "\n", encoding="utf-8")
        return path


# ------------------------------------------------------------------ raw documents


def _tokens(ptr: str) -> tuple[str, ...]:
    return tuple(t.replace("~1", "/").replace("~0", "~") for t in ptr.lstrip("/").split("/")) if ptr else ()


def _leaves(node: Any, path: tuple = ()) -> dict[tuple, Any]:
    """Every scalar, and every list of scalars, by its path. Lists of objects
    (parameters, `anyOf`) are walked by index."""
    out: dict[tuple, Any] = {}
    if isinstance(node, dict) and node:
        for key, value in node.items():
            out.update(_leaves(value, (*path, str(key))))
    elif isinstance(node, list) and any(isinstance(x, dict | list) for x in node):
        for i, value in enumerate(node):
            out.update(_leaves(value, (*path, str(i))))
    else:
        out[path] = node
    return out


_MISSING = object()


def _raw_diff(before: Any, after: Any) -> list[tuple[tuple, Any, Any]]:
    b, a = _leaves(before), _leaves(after)
    keys = sorted(set(b) | set(a))
    return [(k, b.get(k, _MISSING), a.get(k, _MISSING)) for k in keys if b.get(k, _MISSING) != a.get(k, _MISSING)]


# ------------------------------------------------------------------ diffs


def _clean(value: Any) -> Any:
    return None if value is _MISSING else value


def _item(kind: str, element: str | None, change: str, before: Any, after: Any, ptr: str) -> ChangeItem:
    return ChangeItem(kind=kind, element=element, change=change, before=_clean(before),
                      after=_clean(after), pointer=ptr)  # fmt: skip


def _shape(node: Node | None) -> dict[str, Any] | None:
    """What an added or removed element was: its attributes minus where it came from."""
    if node is None:
        return None
    return {k: v for k, v in sorted(node.attrs.items()) if k not in ("source", "pointer")}


def _nearest(graphs: tuple[Graph, Graph], path: tuple) -> str | None:
    """The node whose source pointer is the longest prefix of `path`."""
    best: tuple[int, str] | None = None
    for graph in graphs:
        for node in graph.nodes.values():
            toks = _tokens(node.attrs.get("pointer", ""))
            if toks and path[: len(toks)] == toks and (best is None or len(toks) > best[0]):
                best = (len(toks), node.id)
    return best[1] if best else None


def _attr_type(node: Node) -> Any:
    return "enum" if node.attrs.get("enum") is not None else node.attrs.get("type")


def diff_contract(before: str | Path, after: str | Path) -> list[ChangeItem]:
    """Typed items for two OpenAPI documents, plus `unsupported` for the rest."""
    old_api, new_api = APIAdapter(before), APIAdapter(after)
    old, new = Graph("before"), Graph("after")
    old_api.emit(old)
    new_api.emit(new)
    items: list[ChangeItem] = []
    explains: set[tuple] = set()  # pointers whose whole subtree an item accounts for
    entities: set[str] = set()  # entities whose `required` list an item accounts for

    for nid in sorted(set(old.nodes) | set(new.nodes)):
        b, a = old.nodes.get(nid), new.nodes.get(nid)
        ptrs = {_tokens(n.attrs["pointer"]) for n in (b, a) if n is not None}
        if b is None or a is None:
            node = a or b
            change = "added" if b is None else "removed"
            items.append(_item("api", nid, change, _shape(b), _shape(a), node.attrs["pointer"]))
            explains |= ptrs
            entities.add(node.attrs.get("entity") or "")
            continue
        if b.type != "attribute":
            continue
        typed = False
        for prop, get in (("type", _attr_type), ("required", lambda n: n.attrs.get("required")),
                          ("enum", lambda n: n.attrs.get("enum"))):  # fmt: skip
            if get(b) != get(a):
                items.append(_item("api", nid, prop, get(b), get(a), a.attrs["pointer"]))
                typed = True
                if prop == "required":
                    entities.add(a.attrs.get("entity") or "")
        if typed:
            explains |= ptrs

    for path, b_val, a_val in _raw_diff(old_api.spec, new_api.spec):
        if any(path[: len(p)] == p for p in explains):
            continue
        if len(path) == 4 and path[:2] == ("components", "schemas") and path[3] == "required" and path[2] in entities:
            continue
        element = _nearest((new, old), path)
        items.append(_item("api", element, "unsupported", b_val, a_val, pointer(*path)))
    return items


def diff_config(before: str | Path, after: str | Path) -> list[ChangeItem]:
    """Added, removed and changed values of two YAML or JSON settings files. Comments
    are documentation, not settings, and are not compared."""
    old, new = Graph("before"), Graph("after")
    ConfigAdapter(before).emit(old)
    ConfigAdapter(after).emit(new)
    items = []
    for nid in sorted(set(old.nodes) | set(new.nodes)):
        b, a = old.nodes.get(nid), new.nodes.get(nid)
        if b is None:
            items.append(_item("config", nid, "added", None, a.attrs["value"], a.attrs["pointer"]))
        elif a is None:
            items.append(_item("config", nid, "removed", b.attrs["value"], None, b.attrs["pointer"]))
        elif b.attrs["value"] != a.attrs["value"] or type(b.attrs["value"]) is not type(a.attrs["value"]):
            items.append(_item("config", nid, "value", b.attrs["value"], a.attrs["value"], a.attrs["pointer"]))
    return items


# ------------------------------------------------------------------ a change folder


def ingest_change(change_dir: str | Path, *, root: str | Path | None = None) -> ChangeRecord:
    """Read `change.yaml` in `change_dir` and diff what it names. Paths in it are
    relative to the folder; `root` makes the recorded paths relative."""
    folder = Path(change_dir)
    data = yaml.safe_load((folder / "change.yaml").read_text(encoding="utf-8")) or {}
    record = ChangeRecord(id=str(data["id"]), kind=data["kind"], title=str(data["title"]),
                          document=str(data["document"]))  # fmt: skip
    for side, differ in (("contract", diff_contract), ("config", diff_config)):
        pair = data.get(side)
        if not pair:
            continue
        before, after = folder / pair["before"], folder / pair["after"]
        record.diffed.append(side)
        for label, path in (("before", before), ("after", after)):
            src = Source.of_file(f"{side}_{label}", side, path.resolve(), root)
            record.sources.append(ChangeSource(id=src.id, path=src.path, sha256=src.sha256))
        record.items.extend(differ(before, after))
    record.items.sort(key=lambda i: (i.kind, i.element or "", i.change, i.pointer))
    return record
