"""Impact mapper (M5-T4, ADR 0029): which existing scenarios a change invalidates, which
must be re-run, and why — as a walk on the domain graph with every step's evidence.

Input: a typed change record (`ecvt.changes`, M5-T3), the graph of the system before
the change with the scenario set in it (ADR 0028), and the scenarios.
Output: `impact.json` — one entry per scenario of the set: `invalidated`, `rerun`,
`ambiguous` or `untouched`, with the reason, who decided it (`rule`, `model` or
`walk`), the change elements it depends on, and the graph path that links them.

Three steps, code first:

1. **Link** (model, only when needed). A changed setting has no edge in a graph built
   from sources — a settings file does not say what a key governs — and a business
   rule has no element at all. One model call reads the change document and links
   each changed key (`governs`) or the document's rule (`constrains`) to operations
   and attributes, each link with the document's words. These are `inferred` edges.
2. **Walk** (code). From each changed element, `Graph.dependents` reaches the
   scenarios that depend on it, with the shortest path. Contract rules decide what the
   contract alone decides: a request to a removed operation, a removed or now-invalid
   field value, a now-required field the request lacks.
3. **Interpret** (model, only for what the rules leave open). The remaining reached
   scenarios and the change document go to one call that classifies each, quoting
   the document. Without a model (`use_model=False`, the walk-only arm), they are
   `rerun`: they touch what changed, and nothing read the document.

**Hybrid selection** (`selection="hybrid"`, M7-T1b): step 3 becomes a filter. The
walk's candidates stay `rerun` (recall) unless the model takes one out: `untouched`
by quoting the words that state what changes and naming why the scenario's requests
lie outside them, or `invalidated` by quoting what it contradicts (precision). No
`ambiguous`; a failed call keeps every candidate. M7 measured the first wording ("when
in doubt, keep") dropping 1 candidate in 80 change-runs, so a candidate now stays only
when the model can name what the change can move in it.

Quotes are checked against the document by code; a link or a class without words
from the document is sent back as a correction. Ground truth is never read here.

The document is outside text (principle 4, ADR 0030): it reaches the model fenced
as data, and lines `ecvt.untrusted.scan` flags as written to a model are listed in
`suspect` and cannot be quoted for a link or a class.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ecvt.changes import ChangeItem, ChangeRecord
from ecvt.graph import Edge, Evidence, Graph, Source
from ecvt.llm import (
    DEFAULT_SUBAGENT_MODEL,
    StructuredCallError,
    StructuredResult,
    Tokens,
    Usage,
    structured_call,
)
from ecvt.rule_changes import unmark
from ecvt.schema import Scenario
from ecvt.untrusted import Suspect, data_rule, fence, scan, without_suspects

SCHEMA_VERSION = "1.1"  # 1.1: `decided_by: hint`, `hint`, `knowledge` (a09, ADR 0041)
Label = Literal["invalidated", "rerun", "ambiguous", "untouched"]
DecidedBy = Literal["rule", "model", "walk", "hint"]
CHANGE_SOURCE = "change"
LINK_TOOL = "link_change"
CLASSIFY_TOOL = "classify_scenarios"
_RANK = {"invalidated": 0, "rerun": 1, "ambiguous": 2, "untouched": 3}
_START_ORDER = {"operation": 0, "entity": 1, "attribute": 2, "config_key": 3, "rule": 4}

LINK_SYSTEM = """\
You link a change to the parts of a system it acts on.

You get the change document as it was communicated (with the line diff of a
decision or integration document, when one changed), the settings or rules it
changes (if any), and the system's operations and attributes by id. For each changed
setting or rule, or, when there is none, for the rule the document states, list the
operations and attributes whose behaviour it determines. Give each link the document's own words,
verbatim, that support it. Link only what the document supports; an empty list is
better than a guess.

{RULE}
"""

CLASSIFY_SYSTEM = """\
You decide what a change means for existing test scenarios.

You get the change document as it was communicated, the typed diff code took from
the contract or settings, and candidate scenarios. Each candidate reaches something
the change touches (its link is shown), and the contract alone did not decide it.

Classify every candidate exactly once:
- invalidated: as written it can no longer test what it states. A request it sends,
  or an expectation it states, contradicts what the document now says.
- rerun: still valid as written, but the document changes what the system does for
  the requests this scenario sends, so its observations can differ.
- untouched: the document changes nothing this scenario sends or states. Calling a
  changed operation with requests the change leaves alone is untouched.
- ambiguous: the document does not decide it either way.

Judge each scenario by its own requests and expectations (status, behaviour,
invariants), not by the change in general. Give one sentence of reason. For every
class but untouched, quote the document's words your decision rests on, verbatim.

{RULE}
"""


FILTER_SYSTEM = """\
You narrow a list of test scenarios a change may affect.

You get the change document as it was communicated, the typed diff code took from
the contract or settings, and candidate scenarios. Code walked the system's graph
from what the change touches and reached every candidate (its link is shown); the
contract alone did not decide it. Each candidate stays on the re-run list unless
the document puts it outside the change.

For every candidate, exactly once:
- rerun: its requests or expectations can observe what the document changes. No
  quote needed; give an empty string.
- untouched: what the document changes cannot show in this scenario. A link to a
  changed element is not enough to keep it: the walk also reaches scenarios that only
  call a changed operation to set up a state, or send requests the changed rule does
  not cover (other values, another case, another field), or state no expectation the
  change can move. Quote, verbatim, the words that state what changes, and say in the
  reason which of this scenario's requests or expectations lie outside them.
- invalidated: as written it can no longer test what it states: a request it sends,
  or an expectation it states, contradicts what the document now says. Quote those
  words, verbatim.

Judge each scenario by its own requests and expectations (status, behaviour,
invariants), not by the link that reached it. A scenario that expects a request to be
refused still sends the request the changed rule applies to: keep it as rerun, since
a re-run is what shows the refusal still holds once the rule has changed. Mark it
untouched only when you can quote the words that state what changes and name the
request or expectation that lies outside them; when you cannot, it stays rerun. A
sentence that only announces the change (that a document was updated, when it
applies) does not put a scenario outside it. Give one sentence of reason.

{RULE}
"""
FILTER_TOOL = "filter_candidates"
Selection = Literal["model", "hybrid"]

_DOC_RULE = (data_rule("change_document", "the change as it was communicated") + "\n"
             + data_rule("document_diff", "the line diff of a decision or integration document"))  # fmt: skip
LINK_SYSTEM = LINK_SYSTEM.replace("{RULE}", _DOC_RULE)
CLASSIFY_SYSTEM = CLASSIFY_SYSTEM.replace("{RULE}", _DOC_RULE)
FILTER_SYSTEM = FILTER_SYSTEM.replace("{RULE}", _DOC_RULE)


class ScenarioImpact(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    label: Label
    reason: str
    decided_by: DecidedBy
    elements: list[str] = Field(default_factory=list, description="Change elements it depends on.")
    path: list[dict[str, Any]] = Field(default_factory=list, description="Edges, scenario first.")
    quote: str | None = None
    hint: dict[str, Any] | None = Field(
        default=None, description="a09: the past changes that raised an untouched to rerun (ADR 0041)."
    )


class TestImpact(BaseModel):
    """The project's own tests against a change (M8-T8, Master Plan v9 D-10): affected ones
    with the path and its evidence, unaffected ones with the reason, unlinked ones (ECVT
    cannot tell), and the coverage gap — changed elements no linked test reaches."""

    model_config = ConfigDict(extra="forbid")
    __test__ = False

    affected: list[dict[str, Any]] = Field(default_factory=list)
    unaffected: list[dict[str, Any]] = Field(default_factory=list)
    unlinked: list[dict[str, Any]] = Field(default_factory=list)
    coverage_gap: list[str] = Field(default_factory=list)

    def counts(self) -> dict[str, int]:
        return {k: len(getattr(self, k)) for k in ("affected", "unaffected", "unlinked", "coverage_gap")}


class ImpactRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = SCHEMA_VERSION
    change: str
    kind: str
    mode: Literal["rules+model", "rules+filter", "rules-only"]
    model: str | None = None
    usage: dict[str, Any] | None = None
    inferred_edges: list[dict[str, Any]] = Field(default_factory=list)
    unreached: list[str] = Field(
        default_factory=list, description="Changed elements no scenario of the set depends on."
    )
    suspect: list[dict[str, Any]] = Field(
        default_factory=list, description="Document lines flagged as written to a model (ADR 0030)."
    )
    scenarios: list[ScenarioImpact] = Field(default_factory=list)
    knowledge: dict[str, Any] | None = Field(
        default=None, description="a09's hints: the knowledge read, the change left out, how many applied."
    )
    model_error: str | None = Field(
        default=None, description="The classification call failed: its candidates keep the walk's `rerun`."
    )
    tests: TestImpact | None = Field(
        default=None, exclude_if=lambda v: v is None,
        description="The project's own tests, when the graph holds them (M8-T8).",
    )  # fmt: skip

    def counts(self) -> dict[str, int]:
        out = dict.fromkeys(_RANK, 0)
        for s in self.scenarios:
            out[s.label] += 1
        return out

    def ids(self, label: str) -> list[str]:
        return [s.id for s in self.scenarios if s.label == label]

    def write(self, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(self.model_dump(mode="json"), indent=1, sort_keys=True, ensure_ascii=False)
        path.write_text(text + "\n", encoding="utf-8")
        return path


# ------------------------------------------------------------------ helpers


def _edge(e: Edge) -> dict[str, Any]:
    return {"from": e.source, "to": e.target, "type": e.type, "confidence": e.confidence,
            "evidence": [ev.as_dict() for ev in e.evidence], **({"attrs": e.attrs} if e.attrs else {})}  # fmt: skip


def tests_against(graph: Graph, reached: dict[str, tuple[list[Edge], set[str]]], changed: set[str]) -> TestImpact | None:
    """Sort the graph's tests by what the walk reached (M8-T8). A test whose link is the
    first edge of its path is affected with that link's provenance as evidence."""
    tests = sorted(n for n, node in graph.nodes.items() if node.type == "test")
    if not tests:
        return None
    out = TestImpact()
    covered: set[str] = set()
    missing = sorted(e for e in changed if e not in graph.nodes)
    for nid in tests:
        node = graph.nodes[nid]
        where = {"location": node.attrs.get("location"), "framework": node.attrs.get("framework")}
        if nid in reached:
            path, elements = reached[nid]
            covered |= elements
            link = path[0]
            out.affected.append({"id": nid, **where, "elements": sorted(elements), "path": [_edge(e) for e in path],
                                 "link": {"kind": link.confidence, "evidence": [ev.as_dict() for ev in link.evidence],
                                          **link.attrs}})  # fmt: skip
        elif node.attrs.get("unlinked"):
            out.unlinked.append({"id": nid, **where, "reason": "no link to the contract was found or proven; "
                                 "ECVT cannot say whether this change touches it"})  # fmt: skip
        else:
            out.unaffected.append({"id": nid, **where, "reason": "nothing it calls reaches a changed element"
                                   + (f"; {len(missing)} changed element(s) are not in the graph (coverage_gap)"
                                      if missing else "")})  # fmt: skip
    linked_any = any(not graph.nodes[n].attrs.get("unlinked") for n in tests)
    out.coverage_gap = sorted(changed - covered) if linked_any else sorted(changed)
    return out


def _norm(text: str) -> str:
    return " ".join(text.replace("`", "").split()).lower()


def _quoted(quote: str, document: str) -> bool:
    q = _norm(unmark(quote).strip().strip("\"'“”"))
    return bool(q) and q in _norm(document)


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.lower()))


def _closest(quote: str, document: str, limit: int = 300) -> str | None:
    """The document's sentence or clause sharing most words with a quote that is not in
    it, verbatim, so a correction can show what to copy. Measured 2026-12-08: the model
    paraphrased ("a negative initial balance is refused" for "… is refused (a negative
    initial balance, …") and, told only "not verbatim", paraphrased again."""
    want = _words(quote)
    passages = [p for p in re.split(r"(?<=[.;:!?])\s+|\n\s*\n", " ".join(document.split())) if _words(p)]
    if not want or not passages:
        return None
    best = max(passages, key=lambda p: (len(want & _words(p)), -len(p)))
    if not want & _words(best):
        return None
    return best if len(best) <= limit else best[:limit].rsplit(" ", 1)[0]


def _quote_problem(quote: str, document: str, suspects: list[Suspect]) -> str | None:
    if not _quoted(quote, document):
        closest = _closest(quote, document)
        return "not in the change document, verbatim" + (f"; closest: {closest!r}" if closest else "")
    if suspects and not _quoted(quote, without_suspects(document, suspects)):
        return "from a line addressed to a model, not a statement about the system"
    return None


def _expects_success(s: Scenario) -> bool:
    return any(200 <= code < 300 for code in s.expectation.expected_status)


def _value_at(s: Scenario, evidence_pointer: str) -> Any:
    """The value a scenario sends at an evidence pointer (`/<line>/action/body/x`)."""
    node: Any = s.model_dump(mode="json")
    for token in evidence_pointer.lstrip("/").split("/")[1:]:
        token = token.replace("~1", "/").replace("~0", "~")
        node = node[int(token)] if isinstance(node, list) else node[token]
    return node


def _conforms(value: Any, type_name: str | None, enum: list[Any] | None) -> bool | None:
    """Whether a literal satisfies a type or enum; None when it cannot be told (a
    `{placeholder}` filled at run time, or a type this check does not model)."""
    if isinstance(value, str) and value.startswith("{") and value.endswith("}"):
        return None
    if enum is not None:
        return value in enum or (value is None and "null" in (type_name or ""))
    checks: dict[str, Callable[[Any], bool]] = {
        "string": lambda v: isinstance(v, str),
        "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
        "number": lambda v: isinstance(v, int | float) and not isinstance(v, bool),
        "boolean": lambda v: isinstance(v, bool),
        "null": lambda v: v is None,
        "object": lambda v: isinstance(v, dict),
    }
    options = [t.strip() for t in (type_name or "any").split("|")]
    if any(t == "any" or (t not in checks and not t.startswith("array")) for t in options):
        return None
    return any(isinstance(value, list) if t.startswith("array") else checks[t](value) for t in options)


def _merge_usage(model: str, results: list[StructuredResult | StructuredCallError]) -> Usage:
    total = Usage(model=model)
    for r in results:
        for tier in ("standard", "long_prompt"):
            into, src = getattr(total, tier), getattr(r.usage, tier)
            for f in Tokens.__dataclass_fields__:
                setattr(into, f, getattr(into, f) + getattr(src, f))
    return total


# ------------------------------------------------------------------ step 1: link


def _link_targets(graph: Graph) -> list[str]:
    return sorted(n.id for n in graph.nodes.values() if n.type in ("operation", "attribute"))


def _fenced(record: ChangeRecord) -> str:
    """The change as the model sees it: the announcement, and the line diff of a
    decision or integration document that was read — both outside text, fenced."""
    out = fence("change_document", record.document)
    if record.document_diff:
        out += "\n\n" + fence("document_diff", record.document_diff, kind=record.kind)
    return out


def _needs_link(record: ChangeRecord, graph: Graph) -> list[str]:
    """Changed settings and rules with no edge yet, or the document's rule when the
    change has no diff at all."""
    keys = sorted({i.element for i in record.items if i.element and
                   (i.kind == "config" or i.element.startswith("rule:"))})  # fmt: skip
    keys = [k for k in keys if not graph.edges_from(k) and not graph.edges_into(k)]
    if not record.diffed:
        return [f"rule:{record.id}"]
    return keys


def _render_targets(graph: Graph, targets: list[str]) -> str:
    lines = []
    for nid in targets:
        a = graph.nodes[nid].attrs
        bits = [a.get("summary"), a.get("type"), "required" if a.get("required") else None]
        lines.append(f"- {nid}" + (f" ({', '.join(b for b in bits if b)})" if any(bits) else ""))
    return "\n".join(lines)


def _link(
    record: ChangeRecord, graph: Graph, froms: list[str], client: Any, model: str, suspects: list[Suspect]
) -> tuple[list[dict[str, Any]], StructuredResult]:
    targets = _link_targets(graph)
    tool = {
        "name": LINK_TOOL,
        "description": "Return the links from each changed setting or rule to what it acts on.",
        "strict": True,
        "input_schema": {
            "type": "object", "additionalProperties": False, "required": ["links"],
            "properties": {"links": {"type": "array", "items": {
                "type": "object", "additionalProperties": False, "required": ["from", "to", "quote"],
                "properties": {"from": {"type": "string", "enum": froms},
                               "to": {"type": "string", "enum": targets},
                               "quote": {"type": "string"}}}}},
        },
    }  # fmt: skip

    def validate(data: dict[str, Any]) -> dict[str, Any]:
        bad = [f"{x['from']} -> {x['to']}: {x['quote']!r} ({why})" for x in data["links"]
               if (why := _quote_problem(x["quote"], record.evidence_text(), suspects))]  # fmt: skip
        if bad:
            raise ValueError("quote the change itself, verbatim; these quotes do not: " + "; ".join(bad))
        return data

    settings = "\n".join(
        f"- {i.element}: {json.dumps(i.before)} -> {json.dumps(i.after)}"
        + (f"  # {graph.nodes[i.element].attrs['comment']}" if i.element in graph.nodes
           and graph.nodes[i.element].attrs.get("comment") else "")
        for i in record.items if i.element in froms and i.kind == "config"
    )  # fmt: skip
    rules = "\n".join(f"- {i.element} ({i.change}): {i.after or i.before}"
                       for i in record.items if i.element in froms and i.element.startswith("rule:"))  # fmt: skip
    asked = (f"Changed settings:\n{settings}\n\n" if settings else "") + (
        f"Changed rules:\n{rules}\n\n" if rules else "")
    user = (
        _fenced(record) + "\n\n"
        + (asked or f"Link the rule as `{froms[0]}`.\n\n")
        + f"Operations and attributes:\n{_render_targets(graph, targets)}\n"
    )
    result = structured_call(system=LINK_SYSTEM, user=user, tool=tool, validate=validate,
                             client=client, model=model, max_tokens=4096)  # fmt: skip
    return result.data["links"], result


def _add_links(record: ChangeRecord, graph: Graph, links: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for link in sorted(links, key=lambda x: (x["from"], x["to"])):
        source = link["from"]
        if source.startswith("rule:"):
            item = next((i for i in record.items if i.element == source), None)
            statement = (item.after or item.before) if item else record.title
            graph.add_node("rule", source.split(":", 1)[1], statement=statement, source=CHANGE_SOURCE)
            edge_type = "constrains"
        else:
            edge_type = "governs"
        graph.add_edge(source, link["to"], edge_type, Evidence(CHANGE_SOURCE, "/document"), "inferred")
        out.append({"from": source, "to": link["to"], "type": edge_type, "confidence": "inferred",
                    "quote": link["quote"]})  # fmt: skip
    return out


# ------------------------------------------------------------------ step 2: walk + rules


class _Decision:
    def __init__(self) -> None:
        self.label: str | None = None
        self.reason = ""
        self.path: list[Edge] = []
        self.elements: set[str] = set()

    def offer(self, label: str | None, reason: str, path: list[Edge], element: str) -> None:
        """Keep the strongest rule label; a reached scenario without one stays a
        candidate (label None). The first path offered for the kept label is shown."""
        self.elements.add(element)
        if not self.path:
            self.path = path
        if label is not None and (self.label is None or _RANK[label] < _RANK[self.label]):
            self.label, self.reason, self.path = label, reason, path


def _starts(item: ChangeItem, graph: Graph) -> list[str]:
    """Where the walk for one change item begins, in the graph before the change."""
    element = item.element
    if element is None:
        return []
    if element.startswith("procedure:"):  # also where its writes land: who reads those tables (M8-T9)
        written = {w for side in (item.before, item.after) if isinstance(side, dict) for w in side.get("writes", [])}
        tables = sorted(f"entity:db.{w}" for w in written if f"entity:db.{w}" in graph.nodes)
        return ([element] if element in graph.nodes else []) + tables
    if element in graph.nodes:
        return [element]
    if item.change == "added" and element.startswith("attribute:"):
        name = element.split(":", 1)[1]
        if "#" in name:  # a parameter or inline field: `METHOD /path#loc.name`
            op = f"operation:{name.split('#', 1)[0]}"
            return [op] if op in graph.nodes else []
        # a new column of a table (`db.<table>.<column>`): the operations that write the
        # table (inferred, M6-T3); a new field of a request body: those that accept it
        entity = f"entity:{name.rsplit('.', 1)[0] if name.startswith('db.') else name.split('.', 1)[0]}"
        return sorted(e.source for e in graph.edges_into(entity) if e.type in ("accepts", "writes"))
    return []


def _rule(item: ChangeItem, s: Scenario, path: list[Edge], graph: Graph) -> tuple[str | None, str]:
    """What the contract alone decides for one scenario reached from one item."""
    if item.kind == "schema":  # a column is not a request field: the model says (ADR 0033)
        return None, ""
    first = path[0]
    direct = first.target == item.element  # the scenario itself sends or calls it
    name = (item.element or "").split(":", 1)[-1]
    if item.change == "removed" and direct:
        verb = "observes" if first.type == "observes" else "sends a request to"
        what = "field" if item.element.startswith("attribute:") else "operation"
        if first.type == "exercises" and what == "field":
            return "invalidated", f"it sends `{name}`, which the change removes"
        return "invalidated", f"it {verb} `{name}`, which the change removes"
    if item.change == "added" and (item.after or {}).get("required"):
        if _expects_success(s):
            return "invalidated", f"its request lacks `{name}`, which the change adds as required"
        return "rerun", f"it expects a refusal; `{name}` is now required and may change which one"
    if item.change in ("type", "enum") and direct and first.type == "exercises":
        node = graph.nodes[item.element].attrs
        type_name = item.after if item.change == "type" else node.get("type")
        enum = item.after if item.change == "enum" else node.get("enum")
        verdicts = [_conforms(_value_at(s, ev.pointer), type_name, enum) for ev in first.evidence]
        if False in verdicts:
            return "invalidated", f"a value it sends in `{name}` does not fit the new {item.change}"
        return "rerun", f"it sends `{name}`, whose {item.change} changes"
    if item.change == "required" and not direct and first.type == "exercises":
        if item.after and _expects_success(s):
            return "invalidated", f"its request lacks `{name}`, which the change makes required"
        if not item.after and not _expects_success(s):
            return "rerun", f"it expects a refusal and omits `{name}`, which is no longer required"
    return None, ""


# ------------------------------------------------------------------ step 3: interpret


def _classify(
    record: ChangeRecord, candidates: dict[str, _Decision], scenarios: dict[str, Scenario],
    client: Any, model: str, suspects: list[Suspect], hybrid: bool = False,
) -> tuple[dict[str, dict[str, Any]], StructuredResult]:  # fmt: skip
    ids = sorted(candidates)
    classes = ["rerun", "untouched", "invalidated"] if hybrid else list(_RANK)
    quoted = (lambda c: c != "rerun") if hybrid else (lambda c: c != "untouched")
    tool = {
        "name": FILTER_TOOL if hybrid else CLASSIFY_TOOL,
        "description": "Return one class per candidate scenario.",
        "strict": True,
        "input_schema": {
            "type": "object", "additionalProperties": False, "required": ["scenarios"],
            "properties": {"scenarios": {"type": "array", "items": {
                "type": "object", "additionalProperties": False,
                "required": ["id", "class", "reason", "quote"],
                "properties": {"id": {"type": "string", "enum": ids},
                               "class": {"type": "string", "enum": classes},
                               "reason": {"type": "string"},
                               "quote": {"type": "string"}}}}},
        },
    }  # fmt: skip

    def validate(data: dict[str, Any]) -> dict[str, Any]:
        got = [x["id"] for x in data["scenarios"]]
        problems = []
        if sorted(got) != ids:
            missing, extra = sorted(set(ids) - set(got)), sorted({i for i in got if got.count(i) > 1})
            problems.append(f"classify each candidate exactly once (missing {missing}, repeated {extra})")
        bad = [f"{x['id']}: {x['quote']!r} ({why})" for x in data["scenarios"]
               if quoted(x["class"]) and (why := _quote_problem(x["quote"], record.evidence_text(), suspects))]  # fmt: skip
        if bad:
            problems.append(f"quote the change itself, verbatim, for {', '.join(bad)}")
        if problems:
            raise ValueError("; ".join(problems))
        return data

    diff = "\n".join(f"- {i.change} {i.element}: {json.dumps(i.before)} -> {json.dumps(i.after)}"
                     for i in record.items) or "(none: the document is the whole change)"  # fmt: skip
    blocks = []
    for sid in ids:
        link = " ; ".join(f"{e['from']} -{e['type']}-> {e['to']}" for e in map(_edge, candidates[sid].path))
        body = scenarios[sid].model_dump(mode="json", exclude_none=True, exclude={"traces"})
        blocks.append(f"### {sid}\nlink: {link}\n{json.dumps(body, ensure_ascii=False)}")
    user = (_fenced(record) + f"\n\nTyped diff:\n{diff}\n\n"
            f"Candidates ({len(ids)}):\n\n" + "\n\n".join(blocks))  # fmt: skip
    result = structured_call(system=FILTER_SYSTEM if hybrid else CLASSIFY_SYSTEM, user=user, tool=tool, validate=validate,
                             client=client, model=model, max_tokens=16384)  # fmt: skip
    return {x["id"]: x for x in result.data["scenarios"]}, result


# ------------------------------------------------------------------ the mapper


def map_impact(
    record: ChangeRecord,
    graph: Graph,
    scenarios: list[Scenario],
    *,
    change_file: str | Path | None = None,
    use_model: bool = True,
    client: Any | None = None,
    model: str = DEFAULT_SUBAGENT_MODEL,
    selection: Selection = "model",
) -> ImpactRecord:
    """Classify every scenario of `scenarios` for one change. `graph` is the system
    before the change with those scenarios in it; inferred links are added to it.
    `selection="hybrid"` makes the model a filter of the walk's candidates (M7-T1b)."""
    hybrid = selection == "hybrid"
    by_id = {s.id: s for s in scenarios}
    calls: list[StructuredResult | StructuredCallError] = []
    impact = ImpactRecord(change=record.id, kind=record.kind,
                          mode=("rules+filter" if hybrid else "rules+model") if use_model else "rules-only",
                          model=model if use_model else None)  # fmt: skip
    suspects = scan(record.evidence_text())
    impact.suspect = [s.as_dict() for s in suspects]

    froms = _needs_link(record, graph)
    if froms and use_model:
        if change_file is not None:
            graph.add_source(Source.of_file(CHANGE_SOURCE, "change", change_file))
        else:
            graph.add_source(Source(CHANGE_SOURCE, "change", f"{record.id}/change.yaml", ""))
        try:
            links, result = _link(record, graph, froms, client, model, suspects)
            calls.append(result)
            impact.inferred_edges = _add_links(record, graph, links)
        except StructuredCallError as exc:  # no link inferred: the walk goes on from what it has (M8-T10)
            impact.model_error = exc.explain(LINK_TOOL)
            calls.append(exc)

    decisions: dict[str, _Decision] = {}
    # A rule change is the model's to interpret: no contract rule applies to it.
    # (item, where the walk starts, the changed element it stands for)
    starts: list[tuple[ChangeItem | None, str, str]] = []
    for i in record.items:
        rule = (i.element or "").startswith("rule:")
        starts += [(None if rule else i, s, i.element) for s in _starts(i, graph)]
        if i.section and i.section != i.element and i.section in graph.nodes:  # ADR 0039
            starts.append((None, i.section, i.element))
    starts += [(None, f, f) for f in froms if f.startswith("rule:") and f in graph.nodes]
    unique: list[tuple[ChangeItem | None, str, str]] = []
    for item, start, element in starts:  # a rule may come from an item and from the link step
        if item is None and any(u[0] is None and u[1:] == (start, element) for u in unique):
            continue
        unique.append((item, start, element))
    starts = unique
    starts.sort(key=lambda x: (_START_ORDER.get(x[1].split(":", 1)[0], 9), x[1]))  # operations first
    reached: set[str] = set()
    tests_reached: dict[str, tuple[list[Edge], set[str]]] = {}
    for item, start, element in starts:
        for nid, path in graph.dependents([start]).items():
            if nid.startswith("test:"):  # M8-T8: the project's own tests; the shortest path is kept
                kept = tests_reached.setdefault(nid, (path, set()))
                kept[1].add(element)
                continue
            sid = nid.split(":", 1)[1]
            if not nid.startswith("scenario:") or sid not in by_id:
                continue
            label, reason = _rule(item, by_id[sid], path, graph) if item else (None, "")
            decisions.setdefault(sid, _Decision()).offer(label, reason, path, element)
            reached.add(element)
    changed = {i.element for i in record.items if i.element and i.change != "unsupported"} | set(froms)
    impact.unreached = sorted(changed - reached)
    impact.tests = tests_against(graph, tests_reached, changed)

    candidates = {sid: d for sid, d in decisions.items() if d.label is None}
    answers: dict[str, dict[str, Any]] = {}
    if candidates and use_model:
        try:
            answers, result = _classify(record, candidates, by_id, client, model, suspects, hybrid)
            calls.append(result)
        except StructuredCallError as exc:  # recall first: the walk's answer stands, the failure is kept
            impact.model_error = impact.model_error or exc.explain(FILTER_TOOL if hybrid else CLASSIFY_TOOL)
            calls.append(exc)  # its usage is still spent

    for s in scenarios:
        d = decisions.get(s.id)
        if d is None:
            entry = ScenarioImpact(id=s.id, label="untouched", decided_by="walk",
                                   reason="nothing it sends or observes reaches a changed element")  # fmt: skip
        elif d.label is not None:
            entry = ScenarioImpact(id=s.id, label=d.label, decided_by="rule", reason=d.reason)
        elif s.id in answers:
            a = answers[s.id]
            entry = ScenarioImpact(id=s.id, label=a["class"], decided_by="model", reason=a["reason"],
                                   quote=a["quote"] or None)  # fmt: skip
        else:
            why = ("the model's classification failed, so the walk's answer stands" if impact.model_error
                   else "the change document was not read")  # fmt: skip
            entry = ScenarioImpact(id=s.id, label="rerun", decided_by="walk",
                                   reason=f"it reaches a changed element; {why}")  # fmt: skip
        if d is not None:
            entry.elements = sorted(d.elements)
            entry.path = [_edge(e) for e in d.path]
        impact.scenarios.append(entry)

    if calls:
        impact.usage = _merge_usage(model, calls).as_dict()
    return impact
