"""Change ingestion (M5-T3, ADR 0027): a change as a typed record of what it touches.

A change is a folder with `change.yaml` (its document, and the contract, settings,
`flags` or `schedules` file before and after). This module diffs the two by code — no model, no external
tool — and writes one item per changed graph element:

| kind     | change                             | element                              |
|----------|------------------------------------|--------------------------------------|
| `api`    | `added` / `removed`                | operation, entity or attribute       |
| `api`    | `type` / `required` / `enum`       | attribute (schema field or parameter)|
| `config` | `added` / `removed` / `value`      | config key, feature flag or scheduled job |
| `schema` | `added` / `removed` / `renamed`    | table (entity) or column (attribute) |
| `schema` | `added` / `removed` / `changed`    | view or procedure (its text, M8-T9)  |
| `schema` | `type` / `required` / `default`    | column                               |
| `schema` | `primary_key` / `unique` / `reference` / `check` | column, or the table if the constraint spans several |
| any      | `unsupported`                      | nearest enclosing element, if any    |

`element` is a node id of the domain graph (ADR 0028), so the impact mapper (M5-T4)
starts its walk from it. Both sides are read through the same adapters that build
the graph, so the diff and the graph cannot disagree on names.

Nothing is dropped silently: every difference between the two documents that no
typed item explains — a summary, a response code, a constraint, a default — becomes
an `unsupported` item with its JSON Pointer. A schema change (M6-T1, ADR 0033) is
read from DDL or Alembic migrations by `ecvt.adapters.sql`; a statement it does not
model is an `unsupported` item with the statement's text. A change with no contract,
settings or schema (a business rule) gets no items; its document is all there is, and reading
it is the model's part of M5-T4.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from ecvt.adapters.api import APIAdapter
from ecvt.adapters.config import ConfigAdapter
from ecvt.adapters.flags import CronAdapter, FlagAdapter
from ecvt.adapters.sql import (
    CONSTRAINT_CHANGE,
    Constraint,
    Schema,
    Table,
    attribute_id,
    build_schema,
    column_attrs,
    entity_id,
)
from ecvt.graph import Graph, Node, Source, pointer

SCHEMA_VERSION = "1.0"
ChangeKind = Literal["api", "config", "schema", "decision", "integration", "business_rule"]
ItemChange = Literal["added", "removed", "renamed", "changed", "type", "required", "enum", "value",
                     "default", "primary_key", "unique", "reference", "check", "unsupported"]  # fmt: skip
TYPED = ("type", "required", "enum")  # attribute properties ADR 0027 models


class ChangeItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["api", "config", "schema", "decision", "integration", "code"]
    element: str | None = Field(description="Graph node id; for `unsupported`, the nearest one.")
    change: ItemChange
    before: Any = None
    after: Any = None
    pointer: str = Field(description="JSON Pointer into the after document, or the before one.")
    rationale: str | None = Field(default=None, description="Rule changes: why it is one (M6-T2).")
    quote: str | None = Field(default=None, description="Rule changes: the document's words.")
    section: str | None = Field(default=None, description="Rule changes: the document section's `rule` node "
                                "(ADR 0039), where the walk also starts.")  # fmt: skip


class ChangeSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str  # contract_|config_ before/after; schema_before|after|migration[_N]
    path: str
    sha256: str


class ChangeRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = SCHEMA_VERSION
    id: str
    kind: ChangeKind
    title: str
    document: str
    diffed: list[Literal["contract", "config", "schema", "document", "code"]] = Field(default_factory=list)
    sources: list[ChangeSource] = Field(default_factory=list)
    items: list[ChangeItem] = Field(default_factory=list)
    document_diff: str | None = Field(
        default=None, description="Decision / integration: the line diff of the document that was read."
    )
    suspect: list[dict[str, Any]] = Field(
        default_factory=list, description="Changed document lines flagged as written to a model (ADR 0030)."
    )
    usage: dict[str, Any] | None = Field(default=None, description="The model call that read the document.")

    def evidence_text(self) -> str:
        """What a quote about this change may come from: the announcement and, for a
        document that was read, its changed and context lines (diff markers off)."""
        if not self.document_diff:
            return self.document
        lines = [ln[2:] for ln in self.document_diff.splitlines() if not ln.startswith("@@")]
        return self.document.rstrip("\n") + "\n" + "\n".join(lines)

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for item in self.items:
            out[item.change] = out.get(item.change, 0) + 1
        return dict(sorted(out.items()))

    def write(self, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = self.model_dump(mode="json")
        for item in data["items"]:  # rule fields only where they mean something
            for key in ("rationale", "quote"):
                if item[key] is None:
                    del item[key]
        text = json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False)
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


OWNERSHIP_EXTENSIONS = frozenset({"x-owner", "x-department"})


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
        if OWNERSHIP_EXTENSIONS & set(path):  # who owns it is not what it does (ADR 0042)
            continue
        if len(path) == 4 and path[:2] == ("components", "schemas") and path[3] == "required" and path[2] in entities:
            continue
        element = _nearest((new, old), path)
        items.append(_item("api", element, "unsupported", b_val, a_val, pointer(*path)))
    return items


def diff_config(before: str | Path, after: str | Path) -> list[ChangeItem]:
    """Added, removed and changed values of two YAML or JSON settings files. Comments
    are documentation, not settings, and are not compared."""
    return _diff_keys(ConfigAdapter(before), ConfigAdapter(after))


def diff_flags(before: str | Path, after: str | Path) -> list[ChangeItem]:
    """Flags added, removed, or whose definition changed (state, variants, default; M8-T9)."""
    return _diff_keys(FlagAdapter(before), FlagAdapter(after))


def diff_schedules(before: str | Path, after: str | Path) -> list[ChangeItem]:
    """Scheduled jobs added, removed, or whose schedule or command changed (M8-T9)."""
    return _diff_keys(CronAdapter(before), CronAdapter(after))


def _diff_keys(before: Any, after: Any) -> list[ChangeItem]:
    """`config` items for two versions of a file read into `config_key` nodes."""
    old, new = Graph("before"), Graph("after")
    before.emit(old)
    after.emit(new)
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


def _column_shape(table: Table, name: str) -> dict[str, Any]:
    return {k: v for k, v in column_attrs(table, table.columns[name]).items() if v not in (None, False)}


def _constraint_items(bt: Table, at: Table, renamed: dict[str, str], new_cols: set[str],
                      gone_cols: set[str]) -> list[ChangeItem]:  # fmt: skip
    """Constraints added or removed, compared in the before table's column names
    (which also name the element). One on a single added or removed column is part
    of that column's item."""

    def in_before_names(c: Constraint) -> Constraint:
        return Constraint(c.kind, tuple(renamed.get(x, x) for x in c.columns), c.detail, c.name)

    before = {c.key(): c for c in bt.constraints}
    after = {in_before_names(c).key(): c for c in at.constraints}
    items = []
    for key in sorted(set(before) ^ set(after)):
        b, a = before.get(key), after.get(key)
        con, table = (a, at) if a is not None else (b, bt)
        if len(con.columns) == 1 and con.columns[0] in (new_cols if a is not None else gone_cols):
            continue
        cols = in_before_names(con).columns if a is not None else con.columns
        element = attribute_id(bt.name, cols[0]) if len(cols) == 1 else entity_id(bt.name)
        ptr = pointer("tables", table.name, "constraints", con.name or f"{con.kind}({','.join(con.columns)})")
        items.append(_item("schema", element, CONSTRAINT_CHANGE[con.kind], b and b.shape(), a and a.shape(), ptr))
    return items


def _table_items(bt: Table | None, at: Table | None) -> list[ChangeItem]:
    if bt is None or at is None:
        t = at or bt
        change = "added" if bt is None else "removed"
        shape = {"columns": sorted(t.columns)}
        items = [_item("schema", entity_id(t.name), change, None if bt is None else shape,
                       shape if bt is None else None, pointer("tables", t.name))]  # fmt: skip
        for name in sorted(t.columns):
            s = _column_shape(t, name)
            items.append(_item("schema", attribute_id(t.name, name), change, None if bt is None else s,
                               s if bt is None else None, pointer("tables", t.name, "columns", name)))  # fmt: skip
        return items
    items = []
    if at.name != bt.name:
        items.append(_item("schema", entity_id(bt.name), "renamed", bt.name, at.name, pointer("tables", at.name)))
    by_origin = {(c.origin or c.name): c for c in at.columns.values()}
    renamed = {c.name: c.origin for c in at.columns.values() if c.origin and c.origin != c.name}
    new_cols = {c.name for o, c in by_origin.items() if o not in bt.columns}
    gone_cols = {n for n in bt.columns if n not in by_origin}
    for origin in sorted(set(bt.columns) | set(by_origin)):
        bc, ac = bt.columns.get(origin), by_origin.get(origin)
        if bc is None or ac is None:
            t, name = (at, ac.name) if bc is None else (bt, bc.name)
            change = "added" if bc is None else "removed"
            s = _column_shape(t, name)
            items.append(_item("schema", attribute_id(t.name, name), change, None if bc is None else s,
                               s if bc is None else None, pointer("tables", t.name, "columns", name)))  # fmt: skip
            continue
        element, ptr = attribute_id(bt.name, bc.name), pointer("tables", at.name, "columns", ac.name)
        if ac.name != bc.name:
            items.append(_item("schema", element, "renamed", bc.name, ac.name, ptr))
        b_attrs, a_attrs = column_attrs(bt, bc), column_attrs(at, ac)
        for prop in ("type", "required", "default"):
            if b_attrs[prop] != a_attrs[prop]:
                items.append(_item("schema", element, prop, b_attrs[prop], a_attrs[prop], ptr))
    return items + _constraint_items(bt, at, renamed, new_cols, gone_cols)


def diff_schema(before: list[Path], *, after: list[Path] | None = None,
                migration: list[Path] | None = None) -> list[ChangeItem]:  # fmt: skip
    """Typed items for two schema states. The before state is `before` applied in
    order; the after state is either `after` (a snapshot, read the same way) or
    `migration` applied to the before state, which is the only way a rename is
    seen as one rather than as a removal and an addition. An item on something
    that existed before names it as it was (the node the impact walk starts from);
    an added one, as it is now."""
    if (after is None) == (migration is None):
        raise ValueError("a schema change names either `after` or `migration`")
    old: Schema = build_schema(before).baseline()
    new = build_schema(migration, start=copy.deepcopy(old)) if migration else build_schema(after)
    new_by_origin = {(t.origin or t.name): t for t in new.tables.values()}
    items: list[ChangeItem] = []
    for origin in sorted(set(old.tables) | set(new_by_origin)):
        items += _table_items(old.tables.get(origin), new_by_origin.get(origin))
    for name in sorted(set(old.routines) | set(new.routines)):
        items += _routine_items(name, old, new)
    seen = {u.text for u in old.unsupported}
    known = set(old.tables) | set(new.tables)
    for u in new.unsupported:
        if u.text not in seen:
            element = entity_id(u.table) if u.table in known else None
            items.append(_item("schema", element, "unsupported", None, u.text, pointer("statements", u.at)))
    return items


def routine_shape(schema: Schema, name: str) -> dict[str, Any]:
    """What the graph knows of one view or routine: its kind, a hash of its text, and
    what it reads, writes and calls in that schema (M8-T9)."""
    r = schema.routines[name]
    views = {n for n, x in schema.routines.items() if x.node_type == "view"}
    procedures = set(schema.routines) - views
    return {"kind": r.kind, "body_sha256": r.body_sha256, **r.references(set(schema.tables), views, procedures)}


def _routine_items(name: str, old: Schema, new: Schema) -> list[ChangeItem]:
    """A view or routine added, removed, or changed (its text, case and spacing folded)."""
    b = routine_shape(old, name) if name in old.routines else None
    a = routine_shape(new, name) if name in new.routines else None
    element = (old.routines.get(name) or new.routines[name]).node_id
    ptr = pointer("routines", name)
    if b is None or a is None:
        return [_item("schema", element, "added" if b is None else "removed", b, a, ptr)]
    same = (a["kind"], a["body_sha256"]) == (b["kind"], b["body_sha256"])
    return [] if same else [_item("schema", element, "changed", b, a, ptr)]


def _paths(folder: Path, value: Any) -> list[Path]:
    return [folder / p for p in ([value] if isinstance(value, str) else list(value or []))]


# ------------------------------------------------------------------ a change folder


def _read_document(record: ChangeRecord, folder: Path, block: dict[str, Any], root: str | Path | None,
                   read: bool, client: Any, model: str | None) -> None:  # fmt: skip
    """A decision or integration document's two versions (M6-T2, ADR 0035). With
    `read`, one model call states the rule changes; without it the document stays
    unread, as a business rule's does: one `unsupported` item says how much."""
    from ecvt.llm import DEFAULT_SUBAGENT_MODEL
    from ecvt.rule_changes import changed_sections, diff_documents, read_rule_changes, section_of

    unknown = set(block) - {"before", "after"}
    if unknown or "after" not in block:
        raise ValueError(f"{record.kind}: name `after` (and `before`, unless the document is new)")
    texts = {}
    for label in ("before", "after"):
        if block.get(label):
            path = folder / block[label]
            src = Source.of_file(f"document_{label}", "document", path.resolve(), root)
            record.sources.append(ChangeSource(id=src.id, path=src.path, sha256=src.sha256))
            texts[label] = path.read_text(encoding="utf-8")
    if not read:  # by code: each changed section, unread (ADR 0039)
        diff = diff_documents(texts.get("before"), texts["after"])
        found = changed_sections(texts.get("before"), texts["after"], diff)
        if found:
            record.diffed.append("document")  # by line, into sections; document_diff stays for a read
        for sec in found:
            record.items.append(ChangeItem(kind=record.kind, element=f"rule:{sec['id']}", change=sec["change"],
                                           before=sec["before"], after=sec["after"], pointer=sec["pointer"],
                                           rationale="its lines changed; read by code, not by a model"))  # fmt: skip
        return
    changes, diff, suspects, result = read_rule_changes(
        kind=record.kind, announcement=record.document, before=texts.get("before"), after=texts["after"],
        client=client, model=model or DEFAULT_SUBAGENT_MODEL,
    )
    record.diffed.append("document")
    record.document_diff = diff.text or None
    record.suspect = [s.as_dict() for s in suspects]
    record.usage = result.usage.as_dict() if result is not None else None
    for c in changes:
        record.items.append(ChangeItem(kind=record.kind, element=f"rule:{c['rule']}", change=c["change"],
                                       before=c["before"] or None, after=c["after"] or None,
                                       pointer=c["pointer"], rationale=c["rationale"], quote=c["quote"],
                                       section=(s := section_of(c["pointer"], texts.get("before"), texts["after"]))
                                       and f"rule:{s}"))  # fmt: skip


def ingest_change(
    change_dir: str | Path,
    *,
    root: str | Path | None = None,
    read_documents: bool = False,
    client: Any = None,
    model: str | None = None,
) -> ChangeRecord:
    """Read `change.yaml` in `change_dir` and diff what it names. Paths in it are
    relative to the folder; `root` makes the recorded paths relative. Everything is
    code except a decision or integration document, which only `read_documents`
    reads (one model call, M6-T2)."""
    folder = Path(change_dir)
    data = yaml.safe_load((folder / "change.yaml").read_text(encoding="utf-8")) or {}
    record = ChangeRecord(id=str(data["id"]), kind=data["kind"], title=str(data["title"]),
                          document=str(data["document"]))  # fmt: skip
    for side, differ in (("contract", diff_contract), ("config", diff_config), ("flags", diff_flags),
                         ("schedules", diff_schedules)):  # fmt: skip
        pair = data.get(side)
        if not pair:
            continue
        before, after = folder / pair["before"], folder / pair["after"]
        record.diffed.append(side)
        for label, path in (("before", before), ("after", after)):
            src = Source.of_file(f"{side}_{label}", side, path.resolve(), root)
            record.sources.append(ChangeSource(id=src.id, path=src.path, sha256=src.sha256))
        record.items.extend(differ(before, after))
    if data.get("schema"):
        block = data["schema"]
        unknown = set(block) - {"before", "after", "migration"}
        if unknown:
            raise ValueError(f"schema: unknown key(s) {sorted(unknown)}; use before + after or migration")
        files = {k: _paths(folder, block.get(k)) for k in ("before", "after", "migration")}
        record.diffed.append("schema")
        for label, paths in files.items():
            for i, path in enumerate(paths):
                sid = f"schema_{label}" + (f"_{i + 1}" if len(paths) > 1 else "")
                src = Source.of_file(sid, "schema", path.resolve(), root)
                record.sources.append(ChangeSource(id=src.id, path=src.path, sha256=src.sha256))
        record.items.extend(diff_schema(files["before"], after=files["after"] or None,
                                        migration=files["migration"] or None))  # fmt: skip
    for kind in ("decision", "integration"):
        if data.get(kind):
            if record.kind != kind:
                raise ValueError(f"a `{kind}:` block belongs to a change of kind {kind}, not {record.kind}")
            _read_document(record, folder, data[kind], root, read_documents, client, model)
    record.items.sort(key=lambda i: (i.kind, i.element or "", i.change, i.pointer))
    return record
