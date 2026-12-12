"""TestAdapter (M8-T8, ADR 0051): a project's existing tests as `test` nodes, and a
`tests` edge from each to what it exercises.

Three frameworks, read by code:

- **pytest** (`.py`): `test*` functions and `Test*` class methods. A call
  `<client>.get|post|...("/path")` (or `.request("POST", "/path")`) is a request; a
  call to a function of the same module (or `self.<method>`) is followed one level.
- **xUnit** (`.cs`): `[Fact]` / `[Theory]` methods; `GetAsync`, `PostAsJsonAsync`, ...
  and `new HttpRequestMessage(HttpMethod.X, "/path")`.
- **Postman** (collection `.json`): every request, in its folders.

A request whose method and path match the contract is an `explicit` link. Every link
carries its provenance (Master Plan v9 D-10): `kind` (explicit | inferred),
`mapping_method`, `evidence` (source + pointer to the line or item) and `confidence`
(0..1). A link missing any of them, or pointing at a node the graph does not have, is
not written; `dropped` says why. Tests with no link are kept as nodes (`unlinked`), so
"which of your tests are affected" can also say which ones ECVT cannot tell about.
Inferred links (one strict a02 call, quoted, cost-capped) come from
`agents.a02_domain_intelligence.test_link` and are passed in as `links`.
"""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ecvt.adapters.api import OperationIndex
from ecvt.graph import Evidence, Graph, Source, pointer

KINDS = ("explicit", "inferred")
HTTP_VERBS = frozenset({"get", "post", "put", "patch", "delete", "head", "options"})
FRAMEWORKS = ("pytest", "xunit", "postman")
CONFIDENCE = {"direct": 1.0, "helper": 0.9}  # a request in the test itself, or one helper down
SOURCE_KIND = "tests"


@dataclass(frozen=True)
class Call:
    method: str
    path: str
    pointer: str  # into the test's source: /lines/<n> or a Postman item
    via: str | None = None  # the helper the request was found in


@dataclass
class FoundTest:
    name: str  # node name: <file>::<Class>::<test> (pytest), <file>::<Class>.<Method>, <file>::<folder>/<request>
    framework: str
    source_id: str
    location: str
    pointer: str
    calls: list[Call] = field(default_factory=list)
    body: str = ""  # the test's own text: for a quoted model link, never written to the graph
    first_line: int = 1

    @property
    def node(self) -> str:
        return f"test:{self.name}"


@dataclass(frozen=True)
class TestLink:
    """One test → system link with its provenance. Every field is required."""

    __test__ = False  # not a pytest class

    test: str  # test node id
    target: str  # operation:, entity: or rule: node id
    kind: str | None
    mapping_method: str | None
    evidence: Evidence | None
    confidence: float | None

    def problems(self, graph: Graph) -> list[str]:
        out = [f"no {k}" for k in ("kind", "mapping_method", "evidence", "confidence") if getattr(self, k) in (None, "")]
        if self.kind is not None and self.kind not in KINDS:
            out.append(f"kind {self.kind!r} is not explicit or inferred")
        if self.confidence is not None and not 0.0 <= float(self.confidence) <= 1.0:
            out.append(f"confidence {self.confidence} outside 0..1")
        if self.evidence is not None and self.evidence.source not in graph.sources:
            out.append(f"evidence names unknown source {self.evidence.source!r}")
        for end in (self.test, self.target):
            if end not in graph.nodes:
                out.append(f"no node {end!r}")
        if self.target.split(":", 1)[0] not in ("operation", "entity", "rule"):
            out.append(f"a test links to an operation, entity or rule, not {self.target!r}")
        return out

    def as_dict(self) -> dict[str, Any]:
        return {"test": self.test, "target": self.target, "kind": self.kind, "mapping_method": self.mapping_method,
                "evidence": self.evidence.as_dict() if self.evidence else None, "confidence": self.confidence}  # fmt: skip


# --- paths --------------------------------------------------------------------

_POSTMAN_VAR = re.compile(r"\{\{[^}]*\}\}")


def request_path(url: str) -> str | None:
    """The path part of a test's URL: base URL, `{BASE}` / `{{baseUrl}}` prefixes, query
    and fragment removed; Postman `:id` segments become `{id}`. None if no path is left."""
    url = _POSTMAN_VAR.sub("", url.strip())
    if "://" in url:
        url = urlparse(url).path
    url = url.split("?", 1)[0].split("#", 1)[0]
    if url.startswith("{") and "/" in url:  # f"{BASE}/accounts" or $"{base}/accounts"
        url = url[url.index("}") + 1 :] if url.index("}") < url.index("/") else url
    if not url.startswith("/"):
        return None
    return "/".join("{" + s[1:] + "}" if s.startswith(":") else s for s in url.split("/"))


def _rel(path: Path, root: str | Path | None) -> str:
    if root is not None and path.resolve().is_relative_to(Path(root).resolve()):
        return path.resolve().relative_to(Path(root).resolve()).as_posix()
    return path.as_posix()


def framework_of(path: Path) -> str | None:
    if path.suffix == ".py":
        return "pytest"
    if path.suffix == ".cs":
        return "xunit"
    if path.suffix == ".json":
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return "postman" if isinstance(data, dict) and isinstance(data.get("item"), list) else None
    return None


def find_test_files(paths: Iterable[str | Path]) -> list[Path]:
    """Files, or the test files in folders (`test_*.py`, `*_test.py`, `*Tests.cs`,
    `*.postman_collection.json`)."""
    out: set[Path] = set()
    for p in map(Path, paths):
        if p.is_file():
            out.add(p)
        elif p.is_dir():
            for pattern in ("test_*.py", "*_test.py", "*Tests.cs", "*Test.cs", "*.postman_collection.json"):
                out.update(x for x in p.rglob(pattern) if x.is_file())
        else:
            raise ValueError(f"no test file or folder at {p}")
    return sorted(out)


# --- pytest -------------------------------------------------------------------


def _url_text(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "{x}" for v in node.values)
    return None


def _requests(fn: ast.AST) -> Iterator[tuple[str, str, int]]:
    """(method, url, line) of each HTTP call written in a function."""
    for node in ast.walk(fn):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        attr = node.func.attr.lower()
        kw = {k.arg: k.value for k in node.keywords if k.arg}
        if attr in HTTP_VERBS:
            url = _url_text(node.args[0] if node.args else kw.get("url"))
            method = attr.upper()
        elif attr == "request" and len(node.args) >= 2:
            method = (_url_text(node.args[0]) or "").upper()
            url = _url_text(node.args[1])
        else:
            continue
        if url is not None and method.lower() in HTTP_VERBS:
            yield method, url, node.lineno


def _helpers(fn: ast.AST, module: dict[str, ast.AST], cls: dict[str, ast.AST]) -> Iterator[tuple[str, ast.AST]]:
    for node in ast.walk(fn):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name) and node.func.id in module:
            yield node.func.id, module[node.func.id]
        elif (isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name)
              and node.func.value.id == "self" and node.func.attr in cls):  # fmt: skip
            yield node.func.attr, cls[node.func.attr]


def _is_test(name: str) -> bool:
    return name.startswith("test")


def pytest_tests(path: Path, source_id: str, shown: str) -> list[FoundTest]:
    text = path.read_text(encoding="utf-8")
    tree = ast.parse(text, filename=str(path))
    lines = text.splitlines()
    funcs = (ast.FunctionDef, ast.AsyncFunctionDef)
    module = {n.name: n for n in tree.body if isinstance(n, funcs) and not _is_test(n.name)}
    found: list[tuple[str, ast.AST, dict[str, ast.AST]]] = []
    for node in tree.body:
        if isinstance(node, funcs) and _is_test(node.name):
            found.append((node.name, node, {}))
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            methods = {n.name: n for n in node.body if isinstance(n, funcs)}
            helpers = {k: v for k, v in methods.items() if not _is_test(k)}
            found += [(f"{node.name}::{k}", v, helpers) for k, v in methods.items() if _is_test(k)]
    tests = []
    for name, fn, cls in found:
        calls = [Call(m, p, pointer("lines", ln)) for m, u, ln in _requests(fn) if (p := request_path(u))]
        for helper, body in _helpers(fn, module, cls):
            calls += [Call(m, p, pointer("lines", ln), via=helper) for m, u, ln in _requests(body) if (p := request_path(u))]
        start, end = fn.lineno, getattr(fn, "end_lineno", fn.lineno) or fn.lineno
        tests.append(FoundTest(name=f"{shown}::{name}", framework="pytest", source_id=source_id,
                               location=f"{shown}:{start}", pointer=pointer("lines", start), calls=calls,
                               body="\n".join(lines[start - 1 : end]), first_line=start))  # fmt: skip
    return tests


# --- xUnit --------------------------------------------------------------------

_XUNIT_ATTR = re.compile(r"\[\s*(?:Fact|Theory)\b[^\]]*\]")
_CS_METHOD = re.compile(r"(?:public|private|internal|protected)[\w\s<>,\[\]]*?\s(\w+)\s*\(")
_CS_CLASS = re.compile(r"\bclass\s+(\w+)")
_CS_CALL = re.compile(r"\.(Get|Post|Put|Patch|Delete)(?:AsJson|FromJson)?Async\s*\(\s*\$?@?\"([^\"]*)\"")
_CS_MESSAGE = re.compile(r"new\s+HttpRequestMessage\s*\(\s*HttpMethod\.(\w+)\s*,\s*\$?@?\"([^\"]*)\"")


def _line(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _block(text: str, start: int) -> int:
    """End offset of the brace block that opens at or after `start`."""
    depth, i = 0, text.index("{", start)
    while i < len(text):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return len(text)


def xunit_tests(path: Path, source_id: str, shown: str) -> list[FoundTest]:
    text = path.read_text(encoding="utf-8")
    tests = []
    for attr in _XUNIT_ATTR.finditer(text):
        method = _CS_METHOD.search(text, attr.end())
        if method is None:
            continue
        classes = [m.group(1) for m in _CS_CLASS.finditer(text, 0, attr.start())]
        end = _block(text, method.end())
        body = text[method.start() : end]
        calls = []
        for rx in (_CS_CALL, _CS_MESSAGE):
            for m in rx.finditer(body):
                path_ = request_path(m.group(2))
                if path_ and m.group(1).lower() in HTTP_VERBS:
                    calls.append(Call(m.group(1).upper(), path_, pointer("lines", _line(text, method.start() + m.start()))))
        start = _line(text, method.start())
        cls = f"{classes[-1]}." if classes else ""
        tests.append(FoundTest(name=f"{shown}::{cls}{method.group(1)}", framework="xunit", source_id=source_id,
                               location=f"{shown}:{start}", pointer=pointer("lines", start),
                               calls=sorted(calls, key=lambda c: c.pointer), body=body, first_line=start))  # fmt: skip
    return tests


# --- Postman ------------------------------------------------------------------


def _postman_url(url: Any) -> str | None:
    if isinstance(url, str):
        return url
    if isinstance(url, dict):
        if isinstance(url.get("path"), list):
            return "/" + "/".join(str(s) for s in url["path"])
        return url.get("raw")
    return None


def postman_tests(path: Path, source_id: str, shown: str) -> list[FoundTest]:
    data = json.loads(path.read_text(encoding="utf-8"))
    tests: list[FoundTest] = []

    def walk(items: list[Any], folders: tuple[str, ...], at: tuple[str | int, ...]) -> None:
        for i, item in enumerate(items):
            here = (*at, "item", i)
            name = str(item.get("name") or i)
            if isinstance(item.get("item"), list):
                walk(item["item"], (*folders, name), here)
                continue
            request = item.get("request")
            if request is None:
                continue
            req = {"method": "GET", "url": request} if isinstance(request, str) else request
            method = str(req.get("method") or "GET").upper()
            path_ = request_path(_postman_url(req.get("url")) or "")
            ptr = pointer(*here)
            calls = [Call(method, path_, pointer(*here, "request"))] if path_ and method.lower() in HTTP_VERBS else []
            tests.append(FoundTest(name=f"{shown}::{'/'.join((*folders, name))}", framework="postman",
                                   source_id=source_id, location=f"{shown}#{ptr}", pointer=ptr, calls=calls,
                                   body=json.dumps(item, ensure_ascii=False, indent=1)))  # fmt: skip

    walk(data.get("item") or [], (), ())
    return tests


READERS = {"pytest": pytest_tests, "xunit": xunit_tests, "postman": postman_tests}


def discover(paths: Iterable[str | Path], root: str | Path | None = None) -> tuple[list[FoundTest], list[Source]]:
    tests, sources = [], []
    for path in find_test_files(paths):
        framework = framework_of(path)
        if framework is None:
            continue
        shown = _rel(path, root)
        source = Source.of_file(f"tests:{shown}", SOURCE_KIND, path, root)
        sources.append(source)
        tests += READERS[framework](path, source.id, shown)
    return tests, sources


# --- links --------------------------------------------------------------------


def static_links(tests: Iterable[FoundTest], index: OperationIndex) -> list[TestLink]:
    out = []
    for t in tests:
        for c in t.calls:
            op = index.match(c.method, c.path)
            if op is None:
                continue
            method = f"static:{t.framework}-{'helper' if c.via else 'request'}"
            out.append(TestLink(t.node, f"operation:{op.name}", "explicit", method,
                                Evidence(t.source_id, c.pointer), CONFIDENCE["helper" if c.via else "direct"]))  # fmt: skip
    return out


class TestAdapter:
    """Adds `test` nodes and their `tests` edges. `links` are extra (inferred) links."""

    __test__ = False

    def __init__(self, paths: Iterable[str | Path], index: OperationIndex, *, root: str | Path | None = None,
                 links: Iterable[TestLink] = ()) -> None:  # fmt: skip
        self.tests, self.sources = discover(paths, root)
        self.index = index
        self.extra = list(links)
        self.written: list[TestLink] = []
        self.dropped: list[tuple[TestLink, list[str]]] = []

    def unlinked(self) -> list[FoundTest]:
        """Tests no static link reaches: what the a02 call may be asked about."""
        linked = {link.test for link in static_links(self.tests, self.index)}
        return [t for t in self.tests if t.node not in linked]

    def emit(self, graph: Graph) -> None:
        for source in self.sources:
            graph.add_source(source)
        for t in self.tests:
            graph.add_node("test", t.name, framework=t.framework, location=t.location,
                           source=t.source_id, pointer=t.pointer)  # fmt: skip
        self.written, self.dropped = write_links(graph, [*static_links(self.tests, self.index), *self.extra])
        linked = {link.test for link in self.written}
        for t in self.tests:
            if t.node not in linked:
                graph.nodes[t.node].attrs["unlinked"] = True


def write_links(graph: Graph, links: Iterable[TestLink]) -> tuple[list[TestLink], list[tuple[TestLink, list[str]]]]:
    """Write each link that carries its whole provenance; return (written, dropped)."""
    written, dropped = [], []
    for link in links:
        if problems := link.problems(graph):
            dropped.append((link, problems))
            continue
        graph.add_edge(link.test, link.target, "tests", link.evidence, link.kind,
                       mapping_method=link.mapping_method, score=round(float(link.confidence), 3))  # fmt: skip
        written.append(link)
    return written, dropped
