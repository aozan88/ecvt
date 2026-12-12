"""SQLAdapter: a relational schema as graph nodes (M6-T1, ADR 0033).

A schema state is built by applying files in order to an empty schema: DDL files
(`.sql`) and Alembic migrations (`.py`, their `upgrade()`). Both are read into the
same small set of operations, so a snapshot (`schema.sql`) and a history of
migrations give the same state for the same tables. No database and no dependency:
the statements ECVT models are parsed here, everything else is kept as
`unsupported` with its text, never dropped.

Modelled: tables; columns with type, NOT NULL, DEFAULT; PRIMARY KEY, UNIQUE,
FOREIGN KEY / REFERENCES and CHECK constraints (column or table level, named or
not); unique indexes (as unique constraints); renames of tables and columns; views,
procedures, functions and triggers with what their bodies read, write and call
(`ecvt.adapters.routines`, M8-T9).
Read and ignored, because they change no behaviour: non-unique indexes, transaction
control, `SET`, `ANALYZE`, `COMMENT ON`.

Ids (ADR 0028), kept apart from the contract's by a `db.` prefix:
- `entity:db.transfers`
- `attribute:db.transfers.amount`
- `view:db.daily_totals`, `procedure:db.settle_day` (a function or trigger too)

Edges: entity `has_attribute` attribute; a view or procedure `reads` / `writes` an
entity (or `reads` a view) and `calls` a procedure, all `explicit`: its body says so. A foreign key is an attribute of the
column (`references: accounts.id`), not an edge: which contract entity a table
stores is an inferred link, not something the schema states.

Evidence pointers point into the schema model (`/tables/transfers/columns/amount`);
each node also keeps the file and line that last defined it.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from ecvt.adapters.routines import Routine, dropped, split_routines
from ecvt.graph import Evidence, Graph, Source, pointer

SOURCE_ID = "schema"
CONSTRAINT_CHANGE = {
    "primary": "primary_key",
    "unique": "unique",
    "foreign": "reference",
    "check": "check",
}
_ALIASES = {"INT": "INTEGER", "INT4": "INTEGER", "INT8": "BIGINT", "INT2": "SMALLINT", "BOOL": "BOOLEAN",
            "FLOAT8": "DOUBLE PRECISION", "DECIMAL": "NUMERIC", "SERIAL4": "SERIAL", "SERIAL8": "BIGSERIAL"}  # fmt: skip
_IGNORED = (
    "BEGIN",
    "COMMIT",
    "ROLLBACK",
    "START TRANSACTION",
    "SET ",
    "ANALYZE",
    "VACUUM",
    "COMMENT ON",
)
_COLUMN_STOP = ("NOT", "NULL", "DEFAULT", "PRIMARY", "UNIQUE", "REFERENCES", "CHECK", "CONSTRAINT",
                "GENERATED", "COLLATE", "AUTOINCREMENT", "AUTO_INCREMENT", "IDENTITY")  # fmt: skip


class SchemaError(ValueError):
    """A statement that names something the schema does not have."""


# ------------------------------------------------------------------ the model


@dataclass(frozen=True)
class Constraint:
    kind: str  # primary | unique | foreign | check
    columns: tuple[str, ...]  # () for a table-level check
    detail: str = ""  # foreign: "table(col, ...)"; check: the expression
    name: str | None = None

    def key(self) -> tuple[str, tuple[str, ...], str]:
        return (self.kind, self.columns, self.detail)

    def shape(self) -> dict[str, Any]:
        out: dict[str, Any] = {"columns": list(self.columns)}
        if self.kind == "foreign":
            out["references"] = self.detail
        if self.kind == "check":
            out["check"] = self.detail
        if self.name:
            out["name"] = self.name
        return out


@dataclass
class Column:
    name: str
    type: str
    not_null: bool = False
    default: str | None = None
    origin: str = ""  # its name in the state the diff starts from (renames)
    defined_at: str = ""  # file:line


@dataclass
class Table:
    name: str
    columns: dict[str, Column] = field(default_factory=dict)
    constraints: list[Constraint] = field(default_factory=list)
    origin: str = ""
    defined_at: str = ""

    def has(self, kind: str, columns: tuple[str, ...]) -> bool:
        return any(c.kind == kind and c.columns == columns for c in self.constraints)


@dataclass(frozen=True)
class Unsupported:
    text: str
    table: str | None
    at: str  # file:line


@dataclass
class Schema:
    tables: dict[str, Table] = field(default_factory=dict)
    unsupported: list[Unsupported] = field(default_factory=list)
    indexes: dict[str, tuple[str, Constraint | None]] = field(
        default_factory=dict
    )  # name -> (table, unique)
    routines: dict[str, Routine] = field(default_factory=dict)  # views, procedures, functions, triggers

    def table(self, name: str) -> Table:
        if name not in self.tables:
            raise SchemaError(f"no table {name!r}")
        return self.tables[name]

    def column(self, table: str, name: str) -> Column:
        t = self.table(table)
        if name not in t.columns:
            raise SchemaError(f"no column {table}.{name}")
        return t.columns[name]

    def baseline(self) -> Schema:
        """This state as the start of a diff: every name is its own origin."""
        out = Schema(unsupported=list(self.unsupported), indexes=dict(self.indexes), routines=dict(self.routines))
        for t in self.tables.values():
            cols = {n: replace(c, origin=n) for n, c in t.columns.items()}
            out.tables[t.name] = Table(t.name, cols, list(t.constraints), t.name, t.defined_at)
        return out


# ------------------------------------------------------------------ operations


@dataclass
class Op:
    """One change to a schema state, from SQL or from an Alembic call."""

    action: str
    table: str | None = None
    at: str = ""
    args: dict[str, Any] = field(default_factory=dict)


_KEEP = object()  # an AlterColumn property left as it is


def apply(schema: Schema, op: Op) -> None:
    a, at = op.args, op.at
    if op.action == "unsupported":
        schema.unsupported.append(Unsupported(a["text"], op.table, at))
    elif op.action == "create_table":
        if op.table in schema.tables and a.get("if_not_exists"):
            return
        table = Table(op.table, defined_at=at)
        for col in a["columns"]:
            table.columns[col.name] = replace(col, defined_at=at)
        table.constraints = list(a["constraints"])
        schema.tables[op.table] = table
    elif op.action == "drop_table":
        schema.table(op.table)
        del schema.tables[op.table]
        schema.indexes = {k: v for k, v in schema.indexes.items() if v[0] != op.table}
    elif op.action == "rename_table":
        t = schema.table(op.table)
        del schema.tables[op.table]
        t.name, t.defined_at = a["to"], at
        schema.tables[t.name] = t
        schema.indexes = {
            k: ((t.name, c) if tb == op.table else (tb, c)) for k, (tb, c) in schema.indexes.items()
        }
    elif op.action == "add_column":
        t = schema.table(op.table)
        col = replace(a["column"], defined_at=at, origin="")
        t.columns[col.name] = col
        t.constraints += a.get("constraints", [])
    elif op.action == "drop_column":
        t = schema.table(op.table)
        schema.column(op.table, a["column"])
        del t.columns[a["column"]]
        t.constraints = [c for c in t.constraints if a["column"] not in c.columns]
    elif op.action == "alter_column":
        col = schema.column(op.table, a["column"])
        col.defined_at = at
        if a.get("type", _KEEP) is not _KEEP:
            col.type = a["type"]
        if a.get("not_null", _KEEP) is not _KEEP:
            col.not_null = a["not_null"]
        if a.get("default", _KEEP) is not _KEEP:
            col.default = a["default"]
        if a.get("rename"):
            t = schema.table(op.table)
            new = a["rename"]
            t.columns = {(new if n == col.name else n): c for n, c in t.columns.items()}
            t.constraints = [replace(c, columns=tuple(new if x == col.name else x for x in c.columns))
                             for c in t.constraints]  # fmt: skip
            col.name = new
    elif op.action == "add_constraint":
        t = schema.table(op.table)
        con: Constraint = a["constraint"]
        for name in con.columns:
            schema.column(op.table, name)
        t.constraints.append(con)
        if a.get("index"):
            schema.indexes[a["index"]] = (op.table, con)
    elif op.action == "drop_constraint":
        t = schema.table(op.table)
        before = len(t.constraints)
        t.constraints = [c for c in t.constraints if c.name != a["name"]]
        if len(t.constraints) == before:
            raise SchemaError(f"no constraint {a['name']!r} on {op.table}")
    elif op.action == "create_routine":  # CREATE OR REPLACE and a snapshot read again both replace
        routine: Routine = a["routine"]
        schema.routines[routine.name] = replace(routine, at=at)
    elif op.action == "drop_routine":
        if a["name"] not in schema.routines:
            raise SchemaError(f"no view or routine {a['name']!r}")
        del schema.routines[a["name"]]
    elif op.action == "create_index":
        schema.indexes[a["name"]] = (op.table, None)
    elif op.action == "drop_index":
        table, con = schema.indexes.pop(a["name"], (None, None))
        if con is not None and table in schema.tables:
            t = schema.tables[table]
            t.constraints = [c for c in t.constraints if c is not con]
    else:  # pragma: no cover — every parser emits only the actions above
        raise SchemaError(f"unknown operation {op.action!r}")


# ------------------------------------------------------------------ SQL


def _strip_comments(text: str) -> str:
    """Comments become spaces (newlines kept, so line numbers hold)."""
    out, i, quote = [], 0, None
    while i < len(text):
        ch = text[i]
        if quote:
            out.append(ch)
            if ch == quote:
                quote = None
        elif ch in "'\"`":
            quote = ch
            out.append(ch)
        elif text.startswith("--", i):
            end = text.find("\n", i)
            end = len(text) if end < 0 else end
            out.append(" " * (end - i))
            i = end
            continue
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            end = len(text) if end < 0 else end + 2
            out.append("".join(c if c == "\n" else " " for c in text[i:end]))
            i = end
            continue
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _split(text: str, sep: str) -> list[tuple[str, int]]:
    """Pieces of `text` split on `sep` outside quotes and parentheses, each with the
    offset where it starts."""
    parts, depth, quote, start = [], 0, None, 0
    for i, ch in enumerate(text):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "'\"`":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == sep and depth == 0:
            parts.append((text[start:i], start))
            start = i + 1
    parts.append((text[start:], start))
    return parts


_TOKEN = re.compile(r"""\s*("[^"]*"|`[^`]*`|\[[^\]]*\]|'(?:[^']|'')*'|\(|\)|,|::|[^\s(),]+)""")


def _tokens(text: str) -> list[str]:
    return [m.group(1) for m in _TOKEN.finditer(text) if m.group(1)]


def _ident(token: str) -> str:
    """An identifier: quotes removed; unquoted ones fold to lower case; a schema
    prefix of the default schema dropped."""
    parts = [p for p in re.split(r"\.(?=(?:[^\"]*\"[^\"]*\")*[^\"]*$)", token) if p]
    names = []
    for p in parts:
        if p[0] in '"`[':
            names.append(p[1:-1])
        else:
            names.append(p.lower())
    if len(names) > 1 and names[0] in ("public", "dbo", "main"):
        names = names[1:]
    return ".".join(names)


def _group(tokens: list[str], i: int) -> tuple[list[str], int]:
    """The tokens inside the parentheses that open at `i`, and the index after them."""
    depth, j = 0, i
    while j < len(tokens):
        depth += {"(": 1, ")": -1}.get(tokens[j], 0)
        if depth == 0:
            return tokens[i + 1 : j], j + 1
        j += 1
    raise SchemaError("unbalanced parentheses")


def _join(tokens: list[str]) -> str:
    text = " ".join(tokens)
    return re.sub(r"\s*([(),])\s*", r"\1", text).replace(",", ", ").replace("( ", "(").strip()


def normal_type(text: str) -> str:
    text = re.sub(r"\s+", " ", text.strip().upper())
    text = re.sub(r"\s*\(\s*", "(", text)
    text = re.sub(r"\s*,\s*", ",", text)
    text = re.sub(r"\s*\)", ")", text)
    head, _, rest = text.partition("(")
    head = _ALIASES.get(head.strip(), head.strip())
    return head + ("(" + rest if rest else "")


def _names(tokens: list[str]) -> tuple[str, ...]:
    return tuple(_ident(t) for t in tokens if t != ",")


def _upper(tokens: list[str], i: int, *words: str) -> bool:
    return [t.upper() for t in tokens[i : i + len(words)]] == list(words)


def _skip(tokens: list[str], i: int, *words: str) -> int:
    """Index after the optional words, if they are there."""
    return i + len(words) if _upper(tokens, i, *words) else i


def _reference(tokens: list[str], i: int) -> tuple[str, int]:
    """`REFERENCES t [(cols)] [ON ...]` from the token after REFERENCES."""
    table = _ident(tokens[i])
    i += 1
    cols: tuple[str, ...] = ()
    if i < len(tokens) and tokens[i] == "(":
        inner, i = _group(tokens, i)
        cols = _names(inner)
    while i < len(tokens) and tokens[i].upper() in ("ON", "DELETE", "UPDATE", "CASCADE", "RESTRICT", "SET",
                                                    "NULL", "DEFAULT", "NO", "ACTION", "MATCH", "FULL",
                                                    "SIMPLE", "PARTIAL", "DEFERRABLE", "INITIALLY",
                                                    "DEFERRED", "IMMEDIATE"):  # fmt: skip
        i += 1
    return f"{table}({', '.join(cols)})" if cols else table, i


def _column_def(tokens: list[str]) -> tuple[Column, list[Constraint]]:
    name = _ident(tokens[0])
    i, type_tokens = 1, []
    while i < len(tokens) and tokens[i].upper() not in _COLUMN_STOP:
        if tokens[i] == "(":
            inner, i = _group(tokens, i)
            type_tokens += ["(", *inner, ")"]
            continue
        type_tokens.append(tokens[i])
        i += 1
    col = Column(name, normal_type(" ".join(type_tokens)) if type_tokens else "")
    cons: list[Constraint] = []
    con_name = None
    while i < len(tokens):
        word = tokens[i].upper()
        if word == "CONSTRAINT":
            con_name, i = _ident(tokens[i + 1]), i + 2
            continue
        if _upper(tokens, i, "NOT", "NULL"):
            col.not_null, i = True, i + 2
        elif word == "NULL":
            col.not_null, i = False, i + 1
        elif word == "DEFAULT":
            i += 1
            start = i
            while i < len(tokens) and tokens[i].upper() not in _COLUMN_STOP:
                i = _group(tokens, i)[1] if tokens[i] == "(" else i + 1
            col.default = _join(tokens[start:i])
        elif _upper(tokens, i, "PRIMARY", "KEY"):
            cons.append(Constraint("primary", (name,), name=con_name))
            i = _skip(tokens, i + 2, "AUTOINCREMENT")
        elif word == "UNIQUE":
            cons.append(Constraint("unique", (name,), name=con_name))
            i += 1
        elif word == "REFERENCES":
            ref, i = _reference(tokens, i + 1)
            cons.append(Constraint("foreign", (name,), ref, con_name))
        elif word == "CHECK":
            inner, i = _group(tokens, i + 1)
            cons.append(Constraint("check", (name,), _join(inner), con_name))
        elif word in ("GENERATED", "COLLATE", "AUTOINCREMENT", "AUTO_INCREMENT", "IDENTITY"):
            i += 1
            while i < len(tokens) and tokens[i].upper() not in _COLUMN_STOP:
                i = _group(tokens, i)[1] if tokens[i] == "(" else i + 1
            continue
        else:
            raise SchemaError(f"column {name}: cannot read {' '.join(tokens[i : i + 3])!r}")
        if word != "CONSTRAINT":
            con_name = None
    return col, cons


def _table_constraint(tokens: list[str]) -> Constraint | None:
    """A table-level constraint, or None if `tokens` is a column definition."""
    name, i = None, 0
    if tokens[0].upper() == "CONSTRAINT":
        name, i = _ident(tokens[1]), 2
    if _upper(tokens, i, "PRIMARY", "KEY"):
        return Constraint("primary", _names(_group(tokens, i + 2)[0]), name=name)
    if tokens[i].upper() == "UNIQUE":
        j = _skip(tokens, i + 1, "KEY")
        return Constraint("unique", _names(_group(tokens, j)[0]), name=name)
    if _upper(tokens, i, "FOREIGN", "KEY"):
        cols, j = _group(tokens, i + 2)
        ref, _ = _reference(tokens, j + 1)
        return Constraint("foreign", _names(cols), ref, name)
    if tokens[i].upper() == "CHECK":
        return Constraint("check", (), _join(_group(tokens, i + 1)[0]), name)
    if name is not None:
        raise SchemaError(f"constraint {name}: cannot read it")
    return None


def _create_table(tokens: list[str], at: str) -> Op:
    j = _skip(tokens, 2, "IF", "NOT", "EXISTS")
    if_not_exists, i = j != 2, j
    table = _ident(tokens[i])
    if i + 1 >= len(tokens) or tokens[i + 1] != "(":
        raise SchemaError("CREATE TABLE without a column list")
    body, _ = _group(tokens, i + 1)
    columns, constraints = [], []
    for piece in _split_tokens(body):
        con = _table_constraint(piece)
        if con is not None:
            constraints.append(con)
            continue
        col, cons = _column_def(piece)
        columns.append(col)
        constraints += cons
    return Op("create_table", table, at,
              {"columns": columns, "constraints": constraints, "if_not_exists": if_not_exists})  # fmt: skip


def _split_tokens(tokens: list[str]) -> list[list[str]]:
    parts, depth, cur = [], 0, []
    for t in tokens:
        depth += {"(": 1, ")": -1}.get(t, 0)
        if t == "," and depth == 0:
            parts.append(cur)
            cur = []
        else:
            cur.append(t)
    if cur:
        parts.append(cur)
    return parts


def _alter_action(table: str, tokens: list[str], at: str) -> Op:
    w = [t.upper() for t in tokens]
    if w[0] == "ADD" and (
        len(w) > 1 and w[1] in ("CONSTRAINT", "PRIMARY", "UNIQUE", "FOREIGN", "CHECK")
    ):
        con = _table_constraint(tokens[1:])
        if con is None:
            raise SchemaError("ADD without a constraint")
        return Op("add_constraint", table, at, {"constraint": con})
    if w[0] == "ADD":
        i = _skip(tokens, 1, "COLUMN")
        i = _skip(tokens, i, "IF", "NOT", "EXISTS")
        col, cons = _column_def(tokens[i:])
        return Op("add_column", table, at, {"column": col, "constraints": cons})
    if w[0] == "DROP" and len(w) > 1 and w[1] == "CONSTRAINT":
        i = _skip(tokens, 2, "IF", "EXISTS")
        return Op("drop_constraint", table, at, {"name": _ident(tokens[i])})
    if w[0] == "DROP":
        i = _skip(tokens, 1, "COLUMN")
        i = _skip(tokens, i, "IF", "EXISTS")
        return Op("drop_column", table, at, {"column": _ident(tokens[i])})
    if w[0] == "RENAME" and len(w) > 1 and w[1] == "TO":
        return Op("rename_table", table, at, {"to": _ident(tokens[2])})
    if w[0] == "RENAME":
        i = _skip(tokens, 1, "COLUMN")
        if i + 2 >= len(tokens) or w[i + 1] != "TO":
            raise SchemaError("RENAME without TO")
        return Op(
            "alter_column",
            table,
            at,
            {"column": _ident(tokens[i]), "rename": _ident(tokens[i + 2])},
        )
    if w[0] == "ALTER":
        i = _skip(tokens, 1, "COLUMN")
        col, rest, wr = _ident(tokens[i]), tokens[i + 1 :], w[i + 1 :]
        if wr[:1] == ["TYPE"] or wr[:3] == ["SET", "DATA", "TYPE"]:
            start = 1 if wr[0] == "TYPE" else 3
            end = wr.index("USING") if "USING" in wr else len(rest)
            return Op(
                "alter_column",
                table,
                at,
                {"column": col, "type": normal_type(" ".join(rest[start:end]))},
            )
        if wr == ["SET", "NOT", "NULL"]:
            return Op("alter_column", table, at, {"column": col, "not_null": True})
        if wr == ["DROP", "NOT", "NULL"]:
            return Op("alter_column", table, at, {"column": col, "not_null": False})
        if wr[:2] == ["SET", "DEFAULT"]:
            return Op("alter_column", table, at, {"column": col, "default": _join(rest[2:])})
        if wr == ["DROP", "DEFAULT"]:
            return Op("alter_column", table, at, {"column": col, "default": None})
    raise SchemaError(f"cannot read ALTER TABLE action {' '.join(tokens[:4])!r}")


def _statement(text: str, at: str) -> list[Op]:
    tokens = _tokens(text)
    if not tokens:
        return []
    head = " ".join(tokens[:3]).upper()
    table_hint = None
    try:
        if head.startswith(_IGNORED) or head == "END":
            return []
        if head.startswith(("CREATE TABLE", "CREATE UNLOGGED TABLE", "CREATE TEMP")):
            if tokens[1].upper() != "TABLE":
                raise SchemaError("only plain tables are modelled")
            return [_create_table(tokens, at)]
        if head.startswith("DROP TABLE"):
            i = _skip(tokens, 2, "IF", "EXISTS")
            names = [t for t in tokens[i:] if t != "," and t.upper() not in ("CASCADE", "RESTRICT")]
            return [Op("drop_table", _ident(n), at) for n in names]
        if head.startswith("ALTER TABLE"):
            i = _skip(tokens, 2, "IF", "EXISTS")
            i = _skip(tokens, i, "ONLY")
            table_hint = table = _ident(tokens[i])
            return [_alter_action(table, part, at) for part in _split_tokens(tokens[i + 1 :])]
        if head.startswith(("CREATE INDEX", "CREATE UNIQUE INDEX")):
            unique = tokens[1].upper() == "UNIQUE"
            w = [t.upper() for t in tokens]
            on = w.index("ON")
            name_tokens = [
                t
                for t in tokens[2 + unique : on]
                if t.upper() not in ("CONCURRENTLY", "IF", "NOT", "EXISTS")
            ]
            j = _skip(tokens, on + 1, "ONLY")
            table_hint = table = _ident(tokens[j])
            j += 1
            if w[j] == "USING":
                j += 2
            cols, j = _group(tokens, j)
            name = (
                _ident(name_tokens[0]) if name_tokens else f"{table}_{'_'.join(_names(cols))}_idx"
            )
            if not unique:
                return [Op("create_index", table, at, {"name": name})]
            if j < len(tokens) and w[j] == "WHERE":
                raise SchemaError("a partial unique index is not modelled")
            if any(not re.fullmatch(r"[\w\"`\[\]]+", t) for t in cols if t != ","):
                raise SchemaError("a unique index on an expression is not modelled")
            con = Constraint("unique", _names(cols), name=name)
            return [Op("add_constraint", table, at, {"constraint": con, "index": name})]
        if head.startswith("DROP INDEX"):
            i = _skip(tokens, 2, "CONCURRENTLY")
            i = _skip(tokens, i, "IF", "EXISTS")
            return [Op("drop_index", None, at, {"name": _ident(tokens[i])})]
        name = dropped(text)
        if name is not None:
            return [Op("drop_routine", None, at, {"name": name})]
        raise SchemaError("statement not modelled")
    except (SchemaError, IndexError, ValueError):
        table = table_hint or _table_named(tokens)
        return [Op("unsupported", table, at, {"text": _join(tokens)[:400]})]


def _table_named(tokens: list[str]) -> str | None:
    w = [t.upper() for t in tokens]
    for key in ("TABLE", "ON", "INTO", "UPDATE", "FROM"):
        if key in w and w.index(key) + 1 < len(tokens):
            j = w.index(key) + 1
            while j < len(tokens) and w[j] in ("IF", "NOT", "EXISTS", "ONLY"):
                j += 1
            if j < len(tokens):
                return _ident(tokens[j])
    return None


def sql_ops(text: str, label: str) -> list[Op]:
    clean, routines = split_routines(_strip_comments(text), label)
    ops: list[tuple[int, list[Op]]] = [(int(r.at.rsplit(":", 1)[1]), [Op("create_routine", r.on, r.at, {"routine": r})])
                                       for r in routines]  # fmt: skip
    for piece, offset in _split(clean, ";"):
        if piece.strip():
            lead = len(piece) - len(piece.lstrip())
            line = clean.count("\n", 0, offset + lead) + 1
            ops.append((line, _statement(piece, f"{label}:{line}")))
    return [op for _, group in sorted(ops, key=lambda x: x[0]) for op in group]


# ------------------------------------------------------------------ Alembic

_SA_TYPES = {"String": "VARCHAR", "Unicode": "VARCHAR", "Integer": "INTEGER", "BigInteger": "BIGINT",
             "SmallInteger": "SMALLINT", "Numeric": "NUMERIC", "Float": "FLOAT", "Boolean": "BOOLEAN",
             "Text": "TEXT", "UnicodeText": "TEXT", "DateTime": "TIMESTAMP", "Date": "DATE", "Time": "TIME",
             "LargeBinary": "BLOB", "JSON": "JSON", "Uuid": "UUID", "UUID": "UUID", "Interval": "INTERVAL"}  # fmt: skip


def _lit(node: ast.AST) -> Any:
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.List | ast.Tuple):
        return [_lit(e) for e in node.elts]
    if isinstance(node, ast.Call) and _callee(node) == "text" and node.args:
        return _lit(node.args[0])
    raise SchemaError(f"not a literal: {ast.unparse(node)[:80]}")


def _callee(node: ast.AST) -> str:
    func = node.func if isinstance(node, ast.Call) else node
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return ""


def _kw(call: ast.Call, name: str, default: Any = _KEEP) -> Any:
    for k in call.keywords:
        if k.arg == name:
            return k.value
    return default


def _sa_type(node: ast.AST) -> str:
    name = (
        _callee(node)
        if isinstance(node, ast.Call)
        else (node.attr if isinstance(node, ast.Attribute) else getattr(node, "id", ""))
    )
    base = _SA_TYPES.get(name, name.upper())
    if name == "Enum" and isinstance(node, ast.Call):
        return "ENUM(" + ",".join(repr(_lit(a)) for a in node.args) + ")"
    args = [str(_lit(a)) for a in node.args] if isinstance(node, ast.Call) else []
    return normal_type(base + (f"({','.join(args)})" if args else ""))


def _server_default(node: ast.AST | None) -> str | None:
    if node is None or (isinstance(node, ast.Constant) and node.value is None):
        return None
    value = _lit(node)
    return str(value)


def _sa_column(call: ast.Call) -> tuple[Column, list[Constraint]]:
    name = _lit(call.args[0])
    type_node = next(
        (a for a in call.args[1:] if _callee(a) not in ("ForeignKey", "CheckConstraint")), None
    )
    col = Column(name, _sa_type(type_node) if type_node is not None else "")
    cons: list[Constraint] = []
    pk = _lit(_kw(call, "primary_key", ast.Constant(False)))
    nullable = _kw(call, "nullable", None)
    col.not_null = (not _lit(nullable)) if nullable is not None else False
    default = _kw(call, "server_default", None)
    col.default = _server_default(default)
    if pk:
        cons.append(Constraint("primary", (name,)))
    if _lit(_kw(call, "unique", ast.Constant(False))):
        cons.append(Constraint("unique", (name,)))
    for a in call.args[1:]:
        if _callee(a) == "ForeignKey":
            target = _lit(a.args[0])
            t, _, c = target.rpartition(".")
            cons.append(Constraint("foreign", (name,), f"{t}({c})"))
        elif _callee(a) == "CheckConstraint":
            cons.append(
                Constraint(
                    "check", (name,), _lit(a.args[0]), _lit(_kw(a, "name", ast.Constant(None)))
                )
            )
    return col, cons


def _sa_constraint(call: ast.Call) -> Constraint:
    kind = _callee(call)
    name = _lit(_kw(call, "name", ast.Constant(None)))
    if kind == "PrimaryKeyConstraint":
        return Constraint("primary", tuple(_lit(a) for a in call.args), name=name)
    if kind == "UniqueConstraint":
        return Constraint("unique", tuple(_lit(a) for a in call.args), name=name)
    if kind == "CheckConstraint":
        return Constraint("check", (), _lit(call.args[0]), name)
    if kind == "ForeignKeyConstraint":
        cols, refs = _lit(call.args[0]), _lit(call.args[1])
        table = refs[0].rpartition(".")[0]
        return Constraint(
            "foreign",
            tuple(cols),
            f"{table}({', '.join(r.rpartition('.')[2] for r in refs)})",
            name,
        )
    raise SchemaError(f"{kind} is not modelled")


def _alembic_call(call: ast.Call, at: str, table: str | None = None) -> list[Op]:
    fn = _callee(call)
    args = list(call.args)
    if table is not None and fn not in ("create_index", "drop_index", "create_foreign_key"):
        args = [ast.Constant(table), *args] if fn not in ("drop_constraint",) else args
    if fn == "create_table":
        name = _lit(args[0])
        columns, constraints = [], []
        for a in args[1:]:
            if _callee(a) == "Column":
                col, cons = _sa_column(a)
                columns.append(col)
                constraints += cons
            else:
                constraints.append(_sa_constraint(a))
        return [Op("create_table", name, at, {"columns": columns, "constraints": constraints})]
    if fn == "drop_table":
        return [Op("drop_table", _lit(args[0]), at)]
    if fn == "rename_table":
        return [Op("rename_table", _lit(args[0]), at, {"to": _lit(args[1])})]
    if fn == "add_column":
        col, cons = _sa_column(args[1])
        return [Op("add_column", _lit(args[0]), at, {"column": col, "constraints": cons})]
    if fn == "drop_column":
        return [Op("drop_column", _lit(args[0]), at, {"column": _lit(args[1])})]
    if fn == "alter_column":
        out: dict[str, Any] = {"column": _lit(args[1])}
        if (n := _kw(call, "nullable", None)) is not None:
            out["not_null"] = not _lit(n)
        if (t := _kw(call, "type_", None)) is not None:
            out["type"] = _sa_type(t)
        if (d := _kw(call, "server_default")) is not _KEEP:
            out["default"] = (
                None
                if isinstance(d, ast.Constant) and d.value in (None, False)
                else _server_default(d)
            )
        if (r := _kw(call, "new_column_name", None)) is not None:
            out["rename"] = _lit(r)
        return [Op("alter_column", _lit(args[0]), at, out)]
    if fn in ("create_unique_constraint", "create_check_constraint"):
        name, tbl = _lit(call.args[0]), table or _lit(call.args[1])
        rest = call.args[1:] if table else call.args[2:]
        if fn == "create_unique_constraint":
            con = Constraint("unique", tuple(_lit(rest[0])), name=name)
        else:
            con = Constraint("check", (), _lit(rest[0]), name)
        return [Op("add_constraint", tbl, at, {"constraint": con})]
    if fn == "create_foreign_key":
        name = _lit(call.args[0])
        if table:
            src, ref, cols, rcols = (
                table,
                _lit(call.args[1]),
                _lit(call.args[2]),
                _lit(call.args[3]),
            )
        else:
            src, ref, cols, rcols = (_lit(a) for a in call.args[1:5])
        con = Constraint("foreign", tuple(cols), f"{ref}({', '.join(rcols)})", name)
        return [Op("add_constraint", src, at, {"constraint": con})]
    if fn == "drop_constraint":
        name = _lit(call.args[0])
        tbl = table or _lit(call.args[1] if len(call.args) > 1 else _kw(call, "table_name"))
        return [Op("drop_constraint", tbl, at, {"name": name})]
    if fn == "create_index":
        name = _lit(call.args[0])
        tbl = table or _lit(call.args[1])
        cols = _lit(call.args[1] if table else call.args[2])
        if _lit(_kw(call, "unique", ast.Constant(False))):
            con = Constraint("unique", tuple(cols), name=name)
            return [Op("add_constraint", tbl, at, {"constraint": con, "index": name})]
        return [Op("create_index", tbl, at, {"name": name})]
    if fn == "drop_index":
        return [Op("drop_index", None, at, {"name": _lit(call.args[0])})]
    raise SchemaError(f"op.{fn} is not modelled")


def alembic_ops(text: str, label: str) -> list[Op]:
    """The operations in an Alembic migration's `upgrade()`. `op.execute` with a
    literal string is read as SQL; calls ECVT does not model (data changes, anything
    else) are kept as `unsupported`."""
    tree = ast.parse(text)
    upgrade = next(
        (n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "upgrade"), None
    )
    if upgrade is None:
        raise SchemaError(f"{label}: no upgrade() — not an Alembic migration")
    ops: list[Op] = []

    def visit(body: list[ast.stmt], batch: str | None = None, alias: str | None = None) -> None:
        for stmt in body:
            at = f"{label}:{stmt.lineno}"
            if isinstance(stmt, ast.With):
                item = stmt.items[0]
                if _callee(item.context_expr) == "batch_alter_table" and isinstance(
                    item.optional_vars, ast.Name
                ):
                    visit(stmt.body, _lit(item.context_expr.args[0]), item.optional_vars.id)
                    continue
            if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
                call = stmt.value
                owner = (
                    call.func.value.id
                    if isinstance(call.func, ast.Attribute)
                    and isinstance(call.func.value, ast.Name)
                    else None
                )
                if (
                    owner == "op"
                    and _callee(call) == "execute"
                    and call.args
                    and isinstance(call.args[0], ast.Constant)
                ):
                    ops.extend(replace(o, at=at) for o in sql_ops(str(call.args[0].value), label))
                    continue
                if owner == "op" or (alias and owner == alias):
                    try:
                        ops.extend(_alembic_call(call, at, batch if owner == alias else None))
                    except (SchemaError, IndexError, TypeError, AttributeError) as exc:
                        tbl = batch if owner == alias else _first_str(call)
                        ops.append(
                            Op(
                                "unsupported",
                                tbl,
                                at,
                                {"text": f"{ast.unparse(call)[:300]} ({exc})"},
                            )
                        )
                    continue
            if isinstance(stmt, ast.Pass) or (
                isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant)
            ):
                continue
            ops.append(Op("unsupported", batch, at, {"text": ast.unparse(stmt)[:300]}))

    visit(upgrade.body)
    return ops


def _first_str(call: ast.Call) -> str | None:
    for a in call.args:
        if isinstance(a, ast.Constant) and isinstance(a.value, str):
            return a.value
    return None


# ------------------------------------------------------------------ loading


def file_ops(path: Path, label: str | None = None) -> list[Op]:
    label = label or path.name
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".py":
        return alembic_ops(text, label)
    return sql_ops(text, label)


def build_schema(paths: list[Path], start: Schema | None = None) -> Schema:
    """Apply `paths` in order to `start` (or an empty schema). An operation that
    names a table or column the state does not have is kept as `unsupported`."""
    schema = start or Schema()
    for path in paths:
        for op in file_ops(path):
            try:
                apply(schema, op)
            except SchemaError as exc:
                schema.unsupported.append(
                    Unsupported(f"{op.action} {op.table or ''}: {exc}".strip(), op.table, op.at)
                )
    return schema


# ------------------------------------------------------------------ the graph


def entity_id(table: str) -> str:
    return f"entity:db.{table}"


def attribute_id(table: str, column: str) -> str:
    return f"attribute:db.{table}.{column}"


def column_attrs(table: Table, col: Column) -> dict[str, Any]:
    """What the graph and the diff know of a column."""
    single = {c.kind: c for c in table.constraints if c.columns == (col.name,)}
    pk = "primary" in single or any(
        c.kind == "primary" and col.name in c.columns for c in table.constraints
    )
    return {"type": col.type, "required": bool(col.not_null or pk), "default": col.default,
            "primary_key": "primary" in single,
            "unique": "unique" in single or "primary" in single,
            "references": single["foreign"].detail if "foreign" in single else None}  # fmt: skip


OBJECTS = ("tables", "columns", "constraints", "procedures", "views", "triggers")  # a db source's `objects`
_OBJECT_OF = {"view": "views", "materialized_view": "views", "procedure": "procedures", "function": "procedures",
              "trigger": "triggers"}  # fmt: skip


class SQLAdapter:
    """Emits the tables and columns of a schema state."""

    def __init__(self, schema: Schema, sources: list[Source], *, source_id: str = SOURCE_ID,
                 objects: list[str] | None = None):  # fmt: skip
        self.schema = schema
        self.sources = sources
        self.source_id = source_id
        self.objects = set(OBJECTS if objects is None else objects)

    @classmethod
    def from_files(cls, paths: list[str | Path], *, root: str | Path | None = None,
                   objects: list[str] | None = None) -> SQLAdapter:  # fmt: skip
        files = [Path(p) for p in paths]
        sources = [Source.of_file(SOURCE_ID if len(files) == 1 else f"{SOURCE_ID}_{i + 1}", "schema", p, root)
                   for i, p in enumerate(files)]  # fmt: skip
        return cls(build_schema(files), sources, objects=objects)

    def emit(self, graph: Graph) -> None:
        for src in self.sources:
            graph.add_source(src)
        ev_source = self.sources[-1].id
        for t in sorted(self.schema.tables.values(), key=lambda t: t.name):
            eid = graph.add_node("entity", f"db.{t.name}", source=ev_source, pointer=pointer("tables", t.name),
                                 store="db", defined_at=t.defined_at)  # fmt: skip
            for col in sorted(t.columns.values(), key=lambda c: c.name):
                ptr = pointer("tables", t.name, "columns", col.name)
                aid = graph.add_node("attribute", f"db.{t.name}.{col.name}", source=ev_source, pointer=ptr,
                                     entity=f"db.{t.name}", defined_at=col.defined_at)  # fmt: skip
                graph.nodes[aid].attrs.update(
                    {k: v for k, v in column_attrs(t, col).items() if v is not None}
                )
                graph.add_edge(eid, aid, "has_attribute", Evidence(ev_source, ptr))
        self._emit_routines(graph, ev_source)

    def _emit_routines(self, graph: Graph, ev_source: str) -> None:
        """Views and routines, then what their bodies read, write and call (ADR 0051)."""
        routines = sorted((r for r in self.schema.routines.values() if _OBJECT_OF[r.kind] in self.objects),
                          key=lambda r: r.name)  # fmt: skip
        for r in routines:
            nid = graph.add_node(r.node_type, f"db.{r.name}", source=ev_source, pointer=pointer("routines", r.name),
                                 kind=r.kind, store="db", defined_at=r.at, body_sha256=r.body_sha256)  # fmt: skip
            if r.on:
                graph.nodes[nid].attrs["on"] = r.on
        tables = set(self.schema.tables)
        views = {r.name for r in routines if r.node_type == "view"}
        procedures = {r.name for r in routines if r.node_type == "procedure"}
        kinds = {r.name: r.node_type for r in routines}
        for r in routines:
            here = Evidence(ev_source, pointer("routines", r.name))
            for verb, names in r.references(tables, views, procedures).items():
                for name in names:
                    target = entity_id(name) if name in tables else f"{kinds[name]}:db.{name}"
                    graph.add_edge(r.node_id, target, verb, here)


_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def link_operations(graph: Graph) -> int:
    """Which operations work on which tables, guessed from names (M6-T3, ADR 0033).

    An operation whose path starts with a table's name works on that table: it
    `writes` it (POST, PUT, PATCH, DELETE) or `reads` it (GET). A writing operation
    also `writes` each column named as a field it accepts. The contract says nothing
    of the store, so every such edge is `inferred`, with the operation and the table
    or column as its evidence. Returns how many edges it added."""
    tables = {n.name.split(".", 1)[1]: n for n in graph.nodes.values()
              if n.type == "entity" and n.attrs.get("store") == "db"}  # fmt: skip
    added = 0
    for op in sorted((n for n in graph.nodes.values() if n.type == "operation"), key=lambda n: n.id):
        first = next((s for s in str(op.attrs.get("path", "")).split("/") if s), "")
        table = tables.get(first)
        if table is None:
            continue
        here = Evidence(op.attrs["source"], op.attrs["pointer"])
        verb = "writes" if op.attrs.get("method") in _WRITE_METHODS else "reads"
        graph.add_edge(op.id, table.id, verb,
                       sorted({here, Evidence(table.attrs["source"], table.attrs["pointer"])}), "inferred")  # fmt: skip
        added += 1
        if verb != "writes":
            continue
        fields = {graph.nodes[e.target].name.rsplit(".", 1)[-1] for e in graph.edges_from(op.id)
                  if e.type == "accepts" and graph.nodes[e.target].type == "attribute"}  # fmt: skip
        for e in graph.edges_from(table.id):
            col = graph.nodes[e.target]
            if e.type == "has_attribute" and col.name.rsplit(".", 1)[-1] in fields:
                graph.add_edge(op.id, col.id, "writes",
                               sorted({here, Evidence(col.attrs["source"], col.attrs["pointer"])}), "inferred")  # fmt: skip
                added += 1
    return added
