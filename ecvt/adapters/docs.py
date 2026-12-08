"""DocAdapter: decision records and integration documents as graph nodes, with the
links their text suggests (M6-T2a, ADR 0028).

A document is read by sections (Markdown headings; text before the first heading is
the document's own section). Each section is a `decision` node:

- `decision:<doc>#<section>` — title, the line it starts on, and `kind`
  (`decision` or `integration`).

A section that names parts of the system gets a `rule` node, the statement it makes,
and edges to what it names:

- `decision -decides-> rule` — `explicit`: the section is where the rule is written.
- `rule -constrains-> operation | attribute` — `inferred`.
- `config_key -governs-> operation` — `inferred`, when one section names both: the
  link a settings file never states (M5-T4 asks the model for it).

What counts as naming, by code and no model:
- an operation: `METHOD /path` (a concrete path matches its template: `GET
  /accounts/42/balance` is `GET /accounts/{account_id}/balance`);
- an attribute or a config key: its name in backticks (`from_account`,
  `daily_transfer_limit`). Bare words are not read — "amount" in prose is too common
  to be evidence. A field named beside an operation links only to that operation's
  fields; otherwise to every field of that name.

Every inferred edge is a mention, not a proof: its evidence is the line
(`/lines/<n>`) and its confidence `inferred`, the weakest a source can give.

The bridge to a change (ADR 0039, amending ADR 0035): `ecvt impact` adds a changed
decision or integration document to its graph, both versions under one name
(`document`), and a changed line belongs to the section it falls in
(`section_at`). Without a model each changed section is a change item; with one,
each rule the model states carries the section its quote is in. Either way the walk
starts from the section's `rule` node.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from ecvt.adapters.api import OperationIndex
from ecvt.graph import Evidence, Graph, Source, pointer

DOC_KINDS = ("decision", "integration")
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_OPERATION = re.compile(r"\b(GET|POST|PUT|PATCH|DELETE)\s+`?(/[^\s`'\"),;]*)", re.IGNORECASE)
_TICKED = re.compile(r"`([A-Za-z_][\w.\-]*)`")
_STATUS = re.compile(r"^\s*(status|date|owner|author|department)s?\s*:", re.IGNORECASE)


def slug(text: str) -> str:
    out = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return out[:60] or "section"


@dataclass
class Section:
    title: str
    slug: str
    line: int
    lines: list[tuple[int, str]] = field(default_factory=list)

    def statement(self) -> str:
        """The section's first sentence of prose: what the rule node states."""
        prose = " ".join(t.strip() for _, t in self.lines if t.strip() and not _STATUS.match(t))
        first = re.split(r"(?<=[.!?])\s", prose, maxsplit=1)[0]
        return first[:300]


CHANGE_DOC = "document"  # the name a changed document's sections take in an impact graph


def section_id(slug_: str, name: str = CHANGE_DOC) -> str:
    """`<name>#<section>`, or `<name>` for the text before the first heading: the
    name of a section's `decision` and `rule` nodes."""
    return f"{name}#{slug_}" if slug_ else name


def section_at(secs: list[Section], line: int) -> Section | None:
    """The section a line belongs to: the last one starting on or before it."""
    at = [s for s in secs if s.line <= line]
    return at[-1] if at else None


def sections(text: str, doc_title: str) -> list[Section]:
    out = [Section(doc_title, "", 1)]
    seen: dict[str, int] = {}
    for n, line in enumerate(text.splitlines(), start=1):
        m = _HEADING.match(line)
        if m:
            base = slug(m.group(2))
            seen[base] = seen.get(base, 0) + 1
            name = base if seen[base] == 1 else f"{base}-{seen[base]}"
            out.append(Section(m.group(2).strip(), name, n))
        else:
            out[-1].lines.append((n, line))
    if not any(t.strip() for _, t in out[0].lines):
        out = out[1:]  # nothing before the first heading
    return out


class DocAdapter:
    """Emits the sections of one document. Run after the contract and settings
    adapters: the names it looks for are their nodes."""

    def __init__(self, path: str | Path, *, kind: str = "decision", root: str | Path | None = None,
                 index: OperationIndex | None = None, name: str | None = None,
                 source_id: str | None = None):  # fmt: skip
        if kind not in DOC_KINDS:
            raise ValueError(f"kind must be one of {DOC_KINDS}, not {kind!r}")
        self.path = Path(path)
        self.kind = kind
        self.root = root
        self.index = index
        self.text = self.path.read_text(encoding="utf-8")
        self.name = name or slug(self.path.stem)
        self.source_id = source_id or f"doc_{self.name}"

    def _targets(self, graph: Graph) -> tuple[dict[str, list[str]], dict[str, str]]:
        """Attribute ids by field name, and config key ids by key name."""
        fields: dict[str, list[str]] = defaultdict(list)
        keys: dict[str, str] = {}
        for node in graph.nodes.values():
            if node.type == "attribute":
                fields[re.split(r"[.#]", node.name)[-1]].append(node.id)
            elif node.type == "config_key":
                keys[node.name] = node.id
        return fields, keys

    def _operation(self, graph: Graph, method: str, path: str) -> str | None:
        path = path.rstrip(".:")
        nid = f"operation:{method.upper()} {path}"
        if nid in graph.nodes:
            return nid
        if self.index is not None and (op := self.index.match(method, path)) is not None:
            return f"operation:{op.name}"
        return None

    def emit(self, graph: Graph) -> None:
        graph.add_source(Source.of_file(self.source_id, self.kind, self.path, self.root))
        fields, keys = self._targets(graph)
        for sec in sections(self.text, self.path.stem):
            sid = section_id(sec.slug, self.name)
            did = graph.add_node("decision", sid, title=sec.title, kind=self.kind, source=self.source_id,
                                 pointer=pointer("lines", sec.line))  # fmt: skip
            ops: dict[str, int] = {}
            ticked: dict[str, int] = {}
            for n, line in sec.lines:
                for m in _OPERATION.finditer(line):
                    if (op := self._operation(graph, m.group(1), m.group(2))) is not None:
                        ops.setdefault(op, n)
                for m in _TICKED.finditer(line):
                    ticked.setdefault(m.group(1), n)
            attrs: dict[str, int] = {}
            for name, n in ticked.items():
                cands = fields.get(name, [])
                if ops:  # beside an operation: only its own fields
                    accepted = {
                        e.target for op in ops for e in graph.edges_from(op) if e.type == "accepts"
                    }
                    cands = [c for c in cands if c in accepted]
                for c in cands:
                    attrs.setdefault(c, n)
            settings = {keys[name]: n for name, n in ticked.items() if name in keys}
            if not (ops or attrs or settings):
                continue
            rid = graph.add_node("rule", sid, statement=sec.statement(), source=self.source_id,
                                 pointer=pointer("lines", sec.line))  # fmt: skip
            graph.add_edge(
                did, rid, "decides", Evidence(self.source_id, pointer("lines", sec.line))
            )
            for target, n in sorted({**ops, **attrs}.items()):
                graph.add_edge(
                    rid,
                    target,
                    "constrains",
                    Evidence(self.source_id, pointer("lines", n)),
                    "inferred",
                )
            for key, kn in sorted(settings.items()):
                for op, on in sorted(ops.items()):
                    evidence = sorted({Evidence(self.source_id, pointer("lines", kn)),
                                       Evidence(self.source_id, pointer("lines", on))})  # fmt: skip
                    graph.add_edge(key, op, "governs", evidence, "inferred")
