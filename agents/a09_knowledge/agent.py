"""Knowledge Agent — ECVT (a09, M7-T1, ADR 0041).

What past changes did to scenarios like this one, as a hint the impact mapper can use
only to re-run more. Code only: no model, no embedding.

A **signature** is what a scenario's link to a change looks like, in four parts:

    <change kind> | <item changes> | <path edge types> | <expectation>
    contract      | type           | exercises>accepts | success

- change kind: the record's `kind` (`contract`, `config`, `business_rule`, …);
- item changes: what happened to the elements the scenario depends on (`added`,
  `removed`, `type`, …; an element with no typed item is `changed`), sorted, `+`-joined;
- path edge types: the walk's path from the scenario to the change, edge types in order;
- expectation: `success` (only 2xx expected), `refusal` (no 2xx) or `mixed`.

**Learning** (`learn`): from past change flows — `change.json`, `impact.json` and a07's
`regression.json` — each reached scenario's signature and whether its replay changed
(any a07 class but `unchanged`). Racy scenarios and those on one side only are left
out. Ground truth is never read: the outcome is what the replays observed.

**Hinting** (`apply_hints`), after the model: a scenario the model called `untouched`
becomes `rerun`, `decided_by: hint`, when its signature was seen at least
`MIN_SEEN` times, in at least `MIN_CHANGES` other changes, and changed in at least
`MIN_RATE` of them. The change being mapped is always left out (leave-one-change-out).
A hint never lowers a label, never touches a rule's or the walk's decision, and
keeps the model's quote.

**Pinned to the graph schema** (M8-T9, ADR 0051): a signature is made of edge types,
so a new node or edge type changes what signatures a walk gives. A knowledge file
records `graph_schema`, the schema its flows were walked on (each flow's `graph.json`);
reading it against another graph schema is refused with "rebuild it", never matched
silently. A flow without a `graph.json` is listed under `unpinned`.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "1.1"  # 1.1: graph_schema, unpinned (M8-T9)
MIN_SEEN = 3  # observations of a signature
MIN_CHANGES = 2  # distinct past changes they come from
MIN_RATE = 0.5  # share of them whose replay changed
UNOBSERVED = ("only_before", "only_after")

_AGENT_DIR = Path(__file__).parent


def load_system_prompt() -> str:
    return (_AGENT_DIR / "system_prompt.md").read_text(encoding="utf-8")


# ------------------------------------------------------------------ signature


def expectation(expected_status: Iterable[int]) -> str:
    codes = list(expected_status)
    ok = [200 <= c < 300 for c in codes]
    if ok and all(ok):
        return "success"
    return "mixed" if any(ok) else "refusal"


def signature(kind: str, items: dict[str, str], entry: dict[str, Any], expect: str) -> str | None:
    """The signature of one impact entry; None when the walk did not reach it (no path)."""
    if not entry.get("path"):
        return None
    changes = sorted({items.get(e, "changed") for e in entry.get("elements") or []}) or ["changed"]
    edges = ">".join(e["type"] for e in entry["path"])
    return f"{kind}|{'+'.join(changes)}|{edges}|{expect}"


def item_changes(change: dict[str, Any]) -> dict[str, str]:
    """Element id → what happened to it, from a change record (`change.json`)."""
    out: dict[str, str] = {}
    for item in change.get("items") or []:
        if item.get("element") and item.get("change") != "unsupported":
            out.setdefault(item["element"], item["change"])
    return out


# ------------------------------------------------------------------ knowledge


@dataclass
class Knowledge:
    """Per signature, per past change: [seen, changed]."""

    signatures: dict[str, dict[str, list[int]]] = field(default_factory=dict)
    sources: list[str] = field(default_factory=list)
    graph_schema: str | None = None  # the graph schema the flows were walked on
    unpinned: list[str] = field(default_factory=list)  # flows with no graph.json to read it from

    @property
    def changes(self) -> list[str]:
        return sorted({c for by_change in self.signatures.values() for c in by_change})

    def observe(self, change: dict[str, Any], impact: dict[str, Any], regression: dict[str, Any],
                expectations: dict[str, str]) -> int:  # fmt: skip
        """Add one past flow; returns how many scenarios it contributed."""
        cid = impact.get("change") or change.get("id")
        items = item_changes(change)
        outcome = {s["id"]: s for s in regression.get("scenarios") or []}
        added = 0
        for entry in impact.get("scenarios") or []:
            seen = outcome.get(entry["id"])
            if seen is None or seen.get("racy") or seen["change"] in UNOBSERVED or entry["id"] not in expectations:
                continue
            sig = signature(impact.get("kind", ""), items, entry, expectations[entry["id"]])
            if sig is None:
                continue
            counts = self.signatures.setdefault(sig, {}).setdefault(cid, [0, 0])
            counts[0] += 1
            counts[1] += seen["change"] != "unchanged"
            added += 1
        return added

    def stats(self, sig: str, exclude: Iterable[str] = ()) -> tuple[int, int, list[str]]:
        """(seen, changed, changes) for one signature, without the excluded changes."""
        skip = set(exclude)
        by_change = {c: n for c, n in (self.signatures.get(sig) or {}).items() if c not in skip}
        return sum(n[0] for n in by_change.values()), sum(n[1] for n in by_change.values()), sorted(by_change)

    def to_dict(self) -> dict[str, Any]:
        out = {"schema_version": SCHEMA_VERSION, "graph_schema": self.graph_schema, "sources": sorted(self.sources),
               "signatures": self.signatures}  # fmt: skip
        if self.unpinned:
            out["unpinned"] = sorted(self.unpinned)
        return out

    def write(self, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=1, sort_keys=True) + "\n", encoding="utf-8")
        return path

    @classmethod
    def read(cls, path: str | Path, *, graph_schema: str | None = None) -> Knowledge:
        """A knowledge file. With `graph_schema` (the graph it will hint on), a file
        learned on another graph schema, or on an unknown one, is refused."""
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if str(data.get("schema_version", "")).split(".")[0] != SCHEMA_VERSION.split(".")[0]:
            raise ValueError(f"{path}: knowledge schema {data.get('schema_version')!r} is not {SCHEMA_VERSION}")
        learned = data.get("graph_schema")
        if graph_schema is not None and learned != graph_schema:
            on = f"graph schema {learned}" if learned else "an unrecorded graph schema"
            raise ValueError(f"{path}: learned on {on}, but the graph is {graph_schema}; its signatures would "
                             f"not match. Rebuild it: ecvt knowledge <change flows> -o {path}")  # fmt: skip
        return cls(signatures=data["signatures"], sources=list(data.get("sources") or []), graph_schema=learned,
                   unpinned=list(data.get("unpinned") or []))  # fmt: skip


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _flow_scenarios(flow: Path) -> Path | None:
    for candidate in (flow / "scenarios.jsonl", flow / "before" / "scenarios.jsonl"):
        if candidate.is_file():
            return candidate
    return None


def flow_graph_schema(flow: Path) -> str | None:
    """The schema of the graph a flow was walked on (its `graph.json`), if it kept one."""
    path = flow / "graph.json"
    if not path.is_file():
        return None
    return str(_json(path).get("schema_version") or "") or None


def learn(flow_dirs: Iterable[str | Path], *, graph_schema: str | None = None) -> Knowledge:
    """Knowledge from change flow directories that have a replay (`regression.json`);
    a flow without one is skipped: a prediction alone observed nothing. Flows walked
    on different graph schemas are refused: their signatures do not compare. The
    knowledge's `graph_schema` is theirs; with none recorded, `graph_schema` (the
    current one) and the flows are listed as `unpinned`."""
    from ecvt.graph import SCHEMA_VERSION as GRAPH_SCHEMA
    from ecvt.schema import read_scenarios_jsonl

    knowledge = Knowledge()
    schemas: dict[str, list[str]] = {}
    for flow in sorted(Path(f) for f in flow_dirs):
        scen = _flow_scenarios(flow)
        if not ((flow / "regression.json").is_file() and (flow / "impact.json").is_file() and scen):
            continue
        change = _json(flow / "change.json") if (flow / "change.json").is_file() else {}
        expectations = {s.id: expectation(s.expectation.expected_status) for s in read_scenarios_jsonl(scen)}
        if knowledge.observe(change, _json(flow / "impact.json"), _json(flow / "regression.json"), expectations):
            knowledge.sources.append(flow.as_posix())
            version = flow_graph_schema(flow)
            if version is None:
                knowledge.unpinned.append(flow.as_posix())
            else:
                schemas.setdefault(version, []).append(flow.as_posix())
    if len(schemas) > 1:
        seen = "; ".join(f"{v}: {', '.join(f)}" for v, f in sorted(schemas.items()))
        raise ValueError(f"the flows were walked on different graph schemas ({seen}); re-run the older ones")
    knowledge.graph_schema = next(iter(schemas), None) or graph_schema or GRAPH_SCHEMA
    return knowledge


# ------------------------------------------------------------------ hints


def hint_for(knowledge: Knowledge, sig: str | None, exclude: Iterable[str]) -> dict[str, Any] | None:
    if sig is None:
        return None
    seen, changed, changes = knowledge.stats(sig, exclude)
    if seen < MIN_SEEN or len(changes) < MIN_CHANGES or changed / seen < MIN_RATE:
        return None
    return {"signature": sig, "seen": seen, "changed": changed, "changes": changes}


def apply_hints(impact: Any, items: dict[str, str], expectations: dict[str, str], knowledge: Knowledge,
                *, source: str | None = None) -> Any:  # fmt: skip
    """Raise the model's `untouched` to `rerun` where past changes say this kind of link
    changed the replay. `impact` is an `ecvt.impact.ImpactRecord`; changed in place and
    returned. Leaves out the change being mapped."""
    exclude = [impact.change]
    hints = 0
    for entry in impact.scenarios:
        if entry.label != "untouched" or entry.decided_by != "model" or entry.id not in expectations:
            continue
        sig = signature(impact.kind, items, entry.model_dump(mode="json"), expectations[entry.id])
        hint = hint_for(knowledge, sig, exclude)
        if hint is None:
            continue
        entry.reason = (f"the model found nothing in the document, but in {len(hint['changes'])} past changes "
                        f"{hint['changed']} of {hint['seen']} scenarios linked like this one changed "
                        f"({hint['signature']}); model: {entry.reason}")  # fmt: skip
        entry.label, entry.decided_by, entry.hint = "rerun", "hint", hint
        hints += 1
    impact.knowledge = {"source": source, "changes": [c for c in knowledge.changes if c not in exclude],
                        "excluded": exclude, "signatures": len(knowledge.signatures), "hints": hints}  # fmt: skip
    return impact


def hint_impact(impact: Any, record: Any, scenarios: list[Any], knowledge: Knowledge,
                *, source: str | None = None) -> Any:  # fmt: skip
    """`apply_hints` from a change record and the scenario set."""
    items = item_changes(record.model_dump(mode="json"))
    expectations = {s.id: expectation(s.expectation.expected_status) for s in scenarios}
    return apply_hints(impact, items, expectations, knowledge, source=source)


async def run(payload: dict) -> dict:
    """Pipeline entry: learn from `payload["flows"]` and return the knowledge."""
    return learn(payload.get("flows") or []).to_dict()


__all__ = ["Knowledge", "apply_hints", "expectation", "flow_graph_schema", "hint_for", "hint_impact", "item_changes",
           "learn", "signature"]  # fmt: skip
