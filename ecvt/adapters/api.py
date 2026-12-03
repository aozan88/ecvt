"""APIAdapter: an OpenAPI 3 contract as graph nodes and edges (M5-T2b).

The extraction `ecvt.openapi_reader` does for the generator's prompt, kept with its
JSON Pointers so every edge can say where the contract states it.

Ids (ADR 0028), all derived from the contract:
- `operation:POST /transfers`
- `entity:TransferIn` — a named schema under `components/schemas`
- `attribute:TransferIn.amount` — a property of a named schema
- `attribute:POST /transfers#body.amount` — a property of an inline request body
- `attribute:GET /accounts/{account_id}/balance#path.account_id` — a parameter

Edges: entity `has_attribute` attribute; operation `accepts` its parameters, its
request body's entity and that entity's attributes; operation `returns` the named
schema of each 2xx response.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ecvt.graph import Evidence, Graph, Source, pointer
from ecvt.openapi_reader import _constraints, _resolve, _type_name

METHODS = ("get", "post", "put", "patch", "delete")
SCHEMA_REF = "#/components/schemas/"
SOURCE_ID = "openapi"


def _ref_name(node: Any) -> str | None:
    """The component name a schema node points at, if it is a plain local ref."""
    if isinstance(node, dict) and isinstance(node.get("$ref"), str) and node["$ref"].startswith(SCHEMA_REF):
        return node["$ref"][len(SCHEMA_REF) :]
    return None


def _enum(schema: dict[str, Any]) -> list[Any] | None:
    """The allowed values, also of a nullable enum (`anyOf: [{enum}, {type: null}]`)."""
    if isinstance(schema.get("enum"), list):
        return list(schema["enum"])
    for option in schema.get("anyOf") or schema.get("oneOf") or []:
        if isinstance(option, dict) and isinstance(option.get("enum"), list):
            return list(option["enum"])
    return None


def _segments(path: str) -> list[str]:
    path = path.split("?", 1)[0].split("#", 1)[0]
    return [s for s in path.strip("/").split("/") if s] if path.strip("/") else []


def _is_placeholder(segment: str) -> bool:
    return segment.startswith("{") and segment.endswith("}")


@dataclass
class OperationInfo:
    """What a scenario step needs to find on the graph for one operation."""

    method: str
    path: str
    body_entity: str | None = None  # entity name of a $ref body
    body_fields: dict[str, str] = field(default_factory=dict)  # property -> attribute name
    params: dict[tuple[str, str], str] = field(default_factory=dict)  # (in, name) -> attribute name

    @property
    def name(self) -> str:
        return f"{self.method} {self.path}"

    @property
    def segments(self) -> list[str]:
        return _segments(self.path)


@dataclass
class OperationIndex:
    """The contract's operations, matched by method and path template."""

    operations: list[OperationInfo] = field(default_factory=list)

    def match(self, method: str, path: str) -> OperationInfo | None:
        """The operation a concrete or templated step path calls. A template segment
        `{x}` matches any one segment; a literal must be equal. Among several matches
        the one with the most literal segments wins (`/accounts/me` over
        `/accounts/{id}`)."""
        got = _segments(path)
        best: tuple[int, OperationInfo] | None = None
        for op in self.operations:
            if op.method != method.upper() or len(op.segments) != len(got):
                continue
            literal = 0
            for want, have in zip(op.segments, got, strict=True):
                if _is_placeholder(want):
                    continue
                if want != have:
                    break
                literal += 1
            else:
                if best is None or literal > best[0]:
                    best = (literal, op)
        return best[1] if best else None


class APIAdapter:
    def __init__(self, path: str | Path, *, root: str | Path | None = None, source_id: str = SOURCE_ID):
        self.path = Path(path)
        self.root = root
        self.source_id = source_id
        spec = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(spec, dict):
            raise ValueError(f"{path}: OpenAPI document must be a JSON object")  # noqa: TRY004
        self.spec: dict[str, Any] = spec

    # ------------------------------------------------------------------ index

    def index(self) -> OperationIndex:
        """Operations and the attribute names their inputs map to — the same names
        `emit` writes, without building a graph."""
        ops = []
        for path, method, operation, path_item in self._operations():
            info = OperationInfo(method.upper(), path)
            for loc, name, _schema, _ptr in self._params(path, method, operation, path_item):
                info.params[(loc, name)] = self._param_attr(info.name, loc, name)
            entity, props = self._body(info.name, operation)
            info.body_entity = entity
            info.body_fields = {prop: attr for prop, attr, _s, _p in props}
            ops.append(info)
        return OperationIndex(ops)

    # ------------------------------------------------------------------ emit

    def emit(self, graph: Graph) -> None:
        src = self.source_id
        graph.add_source(Source.of_file(src, "openapi", self.path, self.root))
        schemas = (self.spec.get("components") or {}).get("schemas") or {}
        for name, raw in sorted(schemas.items()):
            schema = _resolve(raw, self.spec)
            if not isinstance(schema, dict):
                continue
            ent = graph.add_node("entity", name, source=src, pointer=pointer("components", "schemas", name),
                                 description=schema.get("description"))  # fmt: skip
            required = set(schema.get("required") or [])
            for prop, prop_raw in sorted((schema.get("properties") or {}).items()):
                ptr = pointer("components", "schemas", name, "properties", prop)
                att = self._attribute(graph, f"{name}.{prop}", prop_raw, ptr, required=prop in required,
                                      location="body", entity=name)  # fmt: skip
                graph.add_edge(ent, att, "has_attribute", Evidence(src, ptr))

        for path, method, operation, path_item in self._operations():
            op_ptr = ("paths", path, method)
            name = f"{method.upper()} {path}"
            op = graph.add_node(
                "operation", name, source=src, pointer=pointer(*op_ptr), method=method.upper(), path=path,
                summary=str(operation.get("summary") or operation.get("operationId") or "") or None,
                status_codes=sorted(str(c) for c in (operation.get("responses") or {})),
            )  # fmt: skip
            for loc, pname, schema_raw, ptr in self._params(path, method, operation, path_item):
                param = _resolve(self._param_node(ptr), self.spec)
                att = self._attribute(graph, self._param_attr(name, loc, pname), schema_raw, ptr,
                                      required=bool(param.get("required")), location=loc)  # fmt: skip
                graph.add_edge(op, att, "accepts", Evidence(src, ptr))
            entity, props = self._body(name, operation)
            body_ptr = pointer(*op_ptr, "requestBody")
            if entity is not None and f"entity:{entity}" in graph.nodes:
                graph.add_edge(op, f"entity:{entity}", "accepts", Evidence(src, body_ptr))
            inline_required = self._inline_required(operation) if entity is None else set()
            for prop, attr, schema_raw, ptr in props:
                if entity is None:
                    self._attribute(graph, attr, schema_raw, ptr, required=prop in inline_required, location="body")
                if f"attribute:{attr}" in graph.nodes:
                    graph.add_edge(op, f"attribute:{attr}", "accepts", Evidence(src, body_ptr if entity else ptr))
            for code, response in sorted((operation.get("responses") or {}).items()):
                if not str(code).startswith("2"):
                    continue
                for media, content in sorted(((_resolve(response, self.spec) or {}).get("content") or {}).items()):
                    ref = _ref_name((content or {}).get("schema"))
                    if ref and f"entity:{ref}" in graph.nodes:
                        ptr = pointer(*op_ptr, "responses", code, "content", media, "schema")
                        graph.add_edge(op, f"entity:{ref}", "returns", Evidence(src, ptr))

    # ------------------------------------------------------------------ helpers

    def _operations(self):
        for path, path_item in sorted((self.spec.get("paths") or {}).items()):
            if not isinstance(path_item, dict):
                continue
            for method in METHODS:
                operation = path_item.get(method)
                if isinstance(operation, dict):
                    yield str(path), method, operation, path_item

    def _params(self, path: str, method: str, operation: dict, path_item: dict):
        """(in, name, schema, pointer) of each parameter; an operation's own
        parameter overrides a path-level one of the same name and location."""
        found: dict[tuple[str, str], tuple[Any, str]] = {}
        for base, items in ((("paths", path), path_item.get("parameters")),
                            (("paths", path, method), operation.get("parameters"))):  # fmt: skip
            for i, item in enumerate(items or []):
                param = _resolve(item, self.spec)
                if isinstance(param, dict) and "name" in param:
                    key = (str(param.get("in", "query")), str(param["name"]))
                    found[key] = (param.get("schema") or {}, pointer(*base, "parameters", i))
        return [(loc, name, schema, ptr) for (loc, name), (schema, ptr) in sorted(found.items())]

    def _param_node(self, ptr: str) -> Any:
        node: Any = self.spec
        for token in ptr.lstrip("/").split("/"):
            token = token.replace("~1", "/").replace("~0", "~")
            node = node[int(token)] if isinstance(node, list) else node[token]
        return node

    @staticmethod
    def _param_attr(op_name: str, loc: str, name: str) -> str:
        return f"{op_name}#{loc}.{name}"

    def _body_schema(self, operation: dict) -> tuple[Any, str | None]:
        body = _resolve(operation.get("requestBody") or {}, self.spec)
        content = (body or {}).get("content") or {} if isinstance(body, dict) else {}
        media = "application/json" if "application/json" in content else next(iter(sorted(content)), None)
        if media is None:
            return None, None
        return (content[media] or {}).get("schema"), media

    def _body(self, op_name: str, operation: dict) -> tuple[str | None, list[tuple[str, str, Any, str]]]:
        """The body's entity name (if a named schema) and (property, attribute name,
        schema, pointer) for each of its properties."""
        raw, media = self._body_schema(operation)
        if raw is None:
            return None, []
        entity = _ref_name(raw)
        schema = _resolve(raw, self.spec)
        if not isinstance(schema, dict):
            return entity, []
        props = []
        method, path = op_name.split(" ", 1)
        for prop, prop_raw in sorted((schema.get("properties") or {}).items()):
            if entity is not None:
                attr = f"{entity}.{prop}"
                ptr = pointer("components", "schemas", entity, "properties", prop)
            else:
                attr = self._param_attr(op_name, "body", prop)
                ptr = pointer("paths", path, method.lower(), "requestBody", "content", media, "schema",
                              "properties", prop)  # fmt: skip
            props.append((prop, attr, prop_raw, ptr))
        return entity, props

    def _inline_required(self, operation: dict) -> set[str]:
        schema = _resolve(self._body_schema(operation)[0] or {}, self.spec)
        return set(schema.get("required") or []) if isinstance(schema, dict) else set()

    def _attribute(self, graph: Graph, name: str, raw: Any, ptr: str, **attrs: Any) -> str:
        schema = _resolve(raw, self.spec)
        schema = schema if isinstance(schema, dict) else {}
        return graph.add_node(
            "attribute", name, source=self.source_id, pointer=ptr, type=_type_name(schema),
            constraints=_constraints(schema) or None, default=schema.get("default"),
            enum=_enum(schema), ref=_ref_name(raw), **attrs,
        )  # fmt: skip
