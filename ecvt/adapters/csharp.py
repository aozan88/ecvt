"""CSharpAdapter: the methods of an ASP.NET + MediatR codebase as graph nodes, and
the calls that link an operation to the steps it runs (M6-T4, ADR 0040).

A change to a system like IKYS is mostly a change to calculation code: no contract,
setting or schema moves, so no other adapter sees it. This adapter reads the C#
sources and adds:

- `code:<namespace>.<class>.<method>` — one node per method with a body (overloads
  share it); the file and the line it starts on.
- `operation -calls-> code` — `explicit`: a controller action's route attributes
  (`[HttpPut]`, `[Route("x")]`, `[HttpGet("x")]`, the class's `[Route]`,
  `[controller]` / `[action]`) state the operation it serves. Only operations the
  contract has are linked.
- `code -calls-> code` — `inferred`: a call resolved by name, not by type. A bare
  call, or one through `this.` / `base.`, goes to the caller's own class when it has
  that method; any other call goes to every method of that name. A MediatR request
  type named in a method (`new XCmd()`, a parameter `XCmd cmd`) goes to the
  `Handle` of the class implementing `IRequestHandler<XCmd, …>`.

`calls` is followed like any dependency: the caller depends on the callee, so a walk
from a changed method reaches every caller up to the operations, then the scenarios.

`method_at(text, line)` gives the method a changed line falls in, by code, as
`section_at` does for a document (ADR 0039).

Read by regular expressions, not a compiler: comments and string literals are
blanked first, so braces in them do not count. What this misses (reflection,
delegates passed around, dependency injection by convention, partial classes split
across files under one name are merged) is a known gap; every edge it writes says
how it was found. A type with a primary constructor (C# 12, `class S(IDb db)`) is a
type, not a method: the methods in its body are read.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from ecvt.adapters.api import OperationIndex, OperationInfo, _is_placeholder, _segments
from ecvt.graph import Evidence, Graph, Source, pointer

SOURCE_KIND = "csharp"
_SKIP_DIRS = {"bin", "obj", ".git", "node_modules"}

_BLANK = re.compile(
    r'//[^\n]*|/\*.*?\*/|\$?@\$?"(?:[^"]|"")*"|\$?"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])+\'',
    re.DOTALL,
)
_NAMESPACE = re.compile(r"\bnamespace\s+([\w.]+)")
_TYPE = re.compile(r"\b(?:record\s+(?:class|struct)|class|struct|record|interface)\s+(\w+)")
_METHOD = re.compile(
    r"\b(?:public|private|protected|internal)\s+(?:(?:static|virtual|override|async|sealed|new|"
    r"abstract|extern|unsafe|partial)\s+)*[\w<>\[\],.?\s]+?\s+(\w+)\s*(?:<[^<>()]*>)?\s*\("
)
# C# 12 primary constructor: `class S(IDb db) { … }` matches `_METHOD` but declares a
# type; its parameters are skipped and its body is read for methods.
_TYPE_HEAD = re.compile(r"\b(?:class|struct|record|interface)\s+\w+\s*(?:<[^<>()]*>)?\s*\($")
_CALL = re.compile(r"(\.\s*)?\b([A-Za-z_]\w*)\s*(?:<[^<>()]*>)?\s*\(")
_WORD = re.compile(r"\b[A-Za-z_]\w*\b")
_HANDLER = re.compile(r"class\s+(\w+)[^{]*?IRequestHandler\s*<\s*(\w+)")
_ATTRS = re.compile(r'(?:\[(?:"[^"]*"|[^\[\]"])*\]\s*)+$')  # a string may hold `[controller]`
_HTTP = re.compile(r'\bHttp(Get|Post|Put|Patch|Delete)\b(?:\s*\(\s*"([^"]*)")?')
_ROUTE = re.compile(r'\bRoute\s*\(\s*"([^"]*)"')
_MODIFIERS = re.compile(r"(?:\b(?:public|internal|sealed|abstract|partial|static)\s*)+$")
_CONSTRAINT = re.compile(r"\{(\w+)(?::[^}]*)?\??\}")


def blank(text: str) -> str:
    """Comments and string literals as spaces, newlines kept: offsets and line
    numbers stay those of the file. Route templates are read before this."""
    return _BLANK.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)


def _line(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _close(text: str, start: int, open_: str, close: str) -> int:
    """The index of the bracket closing the one at `start`, or -1."""
    depth = 0
    for i in range(start, len(text)):
        c = text[i]
        if c == open_:
            depth += 1
        elif c == close:
            depth -= 1
            if depth == 0:
                return i
    return -1


@dataclass
class Method:
    namespace: str
    cls: str
    name: str
    start: int  # offset of the declaration
    end: int  # offset just past the body
    line: int
    end_line: int
    head: str  # the raw text before the declaration: its attributes are read from it
    body: str  # parameters and body, comments and strings blanked
    body_at: int  # offset of `body` in the file

    @property
    def qualified(self) -> str:
        return ".".join(p for p in (self.namespace, self.cls, self.name) if p)


def methods(raw: str) -> list[Method]:
    """The methods with a body (`{…}` or `=> …;`) of one file, in order."""
    text = blank(raw)
    namespaces = [(m.start(), m.group(1)) for m in _NAMESPACE.finditer(text)]
    types = [(m.start(), m.group(1)) for m in _TYPE.finditer(text)]
    out: list[Method] = []
    pos = 0
    while (m := _METHOD.search(text, pos)) is not None:
        paren = text.find("(", m.end() - 1)
        shut = _close(text, paren, "(", ")")
        if shut < 0:
            break
        if _TYPE_HEAD.search(m.group(0)):
            pos = shut + 1
            continue
        rest = re.match(r"\s*(?:where\b[^{;=]*)?", text[shut + 1 :])
        at = shut + 1 + (rest.end() if rest else 0)
        if text.startswith("{", at):
            end = _close(text, at, "{", "}") + 1
        elif text.startswith("=>", at):
            end = text.find(";", at) + 1
        else:  # abstract, interface or extern: no body
            pos = shut + 1
            continue
        if end <= 0:
            break
        ns = next((n for p, n in reversed(namespaces) if p < m.start()), "")
        cls = next((n for p, n in reversed(types) if p < m.start()), "")
        out.append(Method(ns, cls, m.group(1), m.start(), end, _line(text, m.start()),
                          _line(text, end - 1), raw[: m.start()], text[paren:end], paren))  # fmt: skip
        pos = end
    return out


def method_at(raw: str, line: int) -> Method | None:
    """The method a line of a file falls in (declaration to closing brace)."""
    return next((m for m in methods(raw) if m.line <= line <= m.end_line), None)


def _route(head: str) -> list[str]:
    """The attribute block right before a declaration: `[A] [B, C(…)]`."""
    block = _ATTRS.search(head.rstrip())
    return [block.group(0)] if block else []


def _template(*parts: str) -> str:
    path = ""
    for p in parts:
        if not p:
            continue
        if p.startswith(("/", "~/")):
            path = p.lstrip("~")
        else:
            path = f"{path.rstrip('/')}/{p}"
    return "/" + _CONSTRAINT.sub(r"{\1}", path).strip("/")


def _match(index: OperationIndex, method: str, path: str) -> OperationInfo | None:
    """The contract operation a route serves: the index's match, else the same
    comparison ignoring case (ASP.NET routes are case-insensitive)."""
    if (op := index.match(method, path)) is not None:
        return op
    got = [s.lower() for s in _segments(path)]
    for op in index.operations:
        want = op.segments
        if (
            op.method == method.upper()
            and len(want) == len(got)
            and all(
                _is_placeholder(w) or _is_placeholder(h) or w.lower() == h
                for w, h in zip(want, got, strict=True)
            )
        ):
            return op
    return None


@dataclass
class _File:
    source: str
    raw: str
    methods: list[Method]
    handlers: dict[str, str] = field(default_factory=dict)  # request type -> handler class


class CSharpAdapter:
    """Emits the methods under one or more source folders. Run after the contract
    adapter: the operations it links are the contract's nodes."""

    def __init__(self, paths: list[str | Path], *, root: str | Path | None = None,
                 index: OperationIndex | None = None):  # fmt: skip
        self.paths = [Path(p) for p in paths]
        self.root = root
        self.index = index or OperationIndex()
        self.unmatched: list[str] = []  # routes the contract does not have

    def _files(self) -> list[Path]:
        out = []
        for base in self.paths:
            found = [base] if base.is_file() else base.rglob("*.cs")
            out += [p for p in found if not _SKIP_DIRS & set(p.parts)]
        return sorted(set(out))

    def _source_id(self, path: Path) -> str:
        shown = Source.of_file("_", SOURCE_KIND, path, self.root).path
        return f"cs:{shown}"

    def emit(self, graph: Graph) -> None:
        files: list[_File] = []
        for path in self._files():
            raw = path.read_text(encoding="utf-8-sig", errors="replace")
            found = methods(raw)
            if not found:
                continue
            sid = self._source_id(path)
            graph.add_source(Source.of_file(sid, SOURCE_KIND, path, self.root))
            text = blank(raw)
            files.append(_File(sid, raw, found, {req: cls for cls, req in _HANDLER.findall(text)}))

        by_name: dict[str, set[str]] = defaultdict(set)
        by_class: dict[tuple[str, str, str], str] = {}  # (namespace, class, method) -> id
        handle_of: dict[str, str] = {}  # request type -> its handler's Handle
        for f in files:
            for m in f.methods:
                nid = graph.add_node("code", m.qualified, source=f.source, pointer=pointer("lines", m.line),
                                     cls=m.cls, method=m.name)  # fmt: skip
                by_name[m.name].add(nid)
                by_class[(m.namespace, m.cls, m.name)] = nid
                if m.name == "Handle" and m.cls in f.handlers.values():
                    handle_of.update({req: nid for req, cls in f.handlers.items() if cls == m.cls})

        for f in files:
            for m in f.methods:
                nid = f"code:{m.qualified}"
                self._calls(graph, f, m, nid, by_name, by_class, handle_of)
                self._serves(graph, f, m, nid)

    def _calls(self, graph: Graph, f: _File, m: Method, nid: str, by_name: dict[str, set[str]],
               by_class: dict[tuple[str, str, str], str], handle_of: dict[str, str]) -> None:  # fmt: skip
        targets: dict[str, int] = {}
        for c in _CALL.finditer(m.body):
            name = c.group(2)
            if name not in by_name:
                continue
            line = _line(f.raw, m.body_at + c.start())
            own = by_class.get((m.namespace, m.cls, name))
            bare = not c.group(1) or m.body[: c.start()].rstrip().endswith(("this", "base"))
            for t in [own] if bare and own else sorted(by_name[name]):
                targets.setdefault(t, line)
        for w in _WORD.finditer(m.body):
            if w.group(0) in handle_of:
                targets.setdefault(handle_of[w.group(0)], _line(f.raw, m.body_at + w.start()))
        for t, line in sorted(targets.items()):
            if t != nid:
                graph.add_edge(
                    nid, t, "calls", Evidence(f.source, pointer("lines", line)), "inferred"
                )

    def _serves(self, graph: Graph, f: _File, m: Method, nid: str) -> None:
        if not m.cls.endswith("Controller"):
            return
        attrs = " ".join(_route(m.head))
        verbs = _HTTP.findall(attrs)
        if not verbs:
            return
        cls_at = f.raw.rfind(f"class {m.cls}", 0, m.start)
        prefix = _MODIFIERS.sub("", f.raw[:cls_at].rstrip()) if cls_at >= 0 else ""
        base = _ROUTE.findall(" ".join(_route(prefix)))
        own = _ROUTE.findall(attrs)
        controller = m.cls.removesuffix("Controller")
        for verb, inline in verbs:
            template = _template(base[0] if base else "", inline or (own[0] if own else ""))
            template = template.replace("[controller]", controller).replace("[action]", m.name)
            op = _match(self.index, verb, template)
            if op is None:
                self.unmatched.append(f"{verb.upper()} {template}")
                continue
            graph.add_edge(f"operation:{op.name}", nid, "calls",
                           Evidence(f.source, pointer("lines", _line(f.raw, m.start))))  # fmt: skip
