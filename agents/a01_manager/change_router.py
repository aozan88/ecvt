"""a01 Manager, change router (M5-T4a): what to do with a change once its impact is
known — re-run, generate a delta, or ask a person.

Input: the typed change record (`ecvt.changes`, M5-T3) and the impact answer
(`ecvt.impact`, M5-T4). Output: `route.json` — the route, the reason, and the lists
the next stages act on:

- `rerun_only` — re-run the `rerun` scenarios; nothing new is needed.
- `generate_delta` — also generate new edge cases focused on `delta_focus` (a03's
  delta mode, M5-T5), replacing the `invalidated` scenarios.
- `ask_human` — stop and ask `question`; the `ambiguous` scenarios wait on it.

Two routers with the same output, compared on the change benchmark (ROADMAP M5-T4a,
ADR 0025, n >= 10 a side; `scripts/route_benchmark.py`):

- Both: a change whose document has lines written to a model (`impact.suspect`,
  ADR 0030) goes to a person before anything else — no model reads it to route.
- `rules` (default): code. Ambiguous scenarios, or a change nothing links to the
  system, go to a person; invalidated scenarios or any behavioural change call for a
  delta; otherwise a re-run is enough.
- `manager`: one strict model call reads the document, the typed diff and the impact
  answer — in the planner's style (ADR 0020): the model makes the one decision that
  needs reading, code fills in the lists.

The rule router stays the default unless the manager wins the comparison. The static
pipeline (`ecvt run`) is unchanged.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ecvt.changes import ChangeRecord
from ecvt.impact import ImpactRecord
from ecvt.llm import DEFAULT_MANAGER_MODEL, structured_call
from ecvt.untrusted import fence

AGENT_DIR = Path(__file__).resolve().parent
SCHEMA_VERSION = "1.0"
ROUTE_TOOL = "route_change"
ROUTES = ("rerun_only", "generate_delta", "ask_human")
Route = Literal["rerun_only", "generate_delta", "ask_human"]
BEHAVIOURAL = ("added", "removed", "renamed", "changed", "type", "required", "enum", "value", "default",
               "primary_key", "unique", "reference", "check")  # fmt: skip
ROUTER_EFFORT = "low"


class RouteDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = SCHEMA_VERSION
    change: str
    router: Literal["rules", "manager"]
    route: Route
    reason: str
    question: str | None = None
    delta_focus: list[str] = Field(default_factory=list, description="Elements new cases target.")
    rerun: list[str] = Field(default_factory=list)
    invalidated: list[str] = Field(default_factory=list)
    ambiguous: list[str] = Field(default_factory=list)
    model: str | None = None
    usage: dict[str, Any] | None = None

    def write(self, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(self.model_dump(mode="json"), indent=1, sort_keys=True, ensure_ascii=False)
        path.write_text(text + "\n", encoding="utf-8")
        return path


def _lists(impact: ImpactRecord) -> dict[str, list[str]]:
    return {k: impact.ids(k) for k in ("rerun", "invalidated", "ambiguous")}


def _changed(record: ChangeRecord) -> list[str]:
    """What changed, by element: behavioural diff items, or the document's rule when
    there is no diff."""
    elements = {i.element for i in record.items if i.change in BEHAVIOURAL and i.element}
    if not record.diffed:
        elements.add(f"rule:{record.id}")
    return sorted(elements)


def _unlinked(record: ChangeRecord, impact: ImpactRecord) -> list[str]:
    """Changed elements the walk could not reach that existed before the change.
    An added operation is unreached by nature; a setting or rule is unreached
    because nothing links it."""
    added = {i.element for i in record.items if i.change == "added"}
    return [e for e in impact.unreached if e not in added]


def _focus_candidates(record: ChangeRecord, impact: ImpactRecord) -> list[str]:
    elements = set(_changed(record))
    for s in impact.scenarios:
        if s.label == "invalidated":
            elements.update(s.elements)
    return sorted(elements)


# ------------------------------------------------------------------ rules


def _suspect_route(record: ChangeRecord, impact: ImpactRecord, router: str) -> RouteDecision | None:
    """A document with lines written to a model is a person's call (ADR 0030)."""
    if not impact.suspect:
        return None
    lines = ", ".join(str(s["line"]) for s in impact.suspect)
    return RouteDecision(change=record.id, router=router, route="ask_human", **_lists(impact),
                         reason=f"the change document addresses an automated reader (line {lines})",
                         question=(f"The document of \"{record.title}\" contains text written to an AI "
                                   f"reviewer (line {lines}). Is it part of the change, and should "
                                   "the impact stand?"))  # fmt: skip


def route_by_rules(record: ChangeRecord, impact: ImpactRecord) -> RouteDecision:
    if suspect := _suspect_route(record, impact, "rules"):
        return suspect
    lists = _lists(impact)
    reached = any(s.label != "untouched" for s in impact.scenarios)
    unlinked = _unlinked(record, impact)
    base = {"change": record.id, "router": "rules", **lists}
    if lists["ambiguous"]:
        ids = ", ".join(lists["ambiguous"])
        return RouteDecision(**base, route="ask_human",
                             reason=f"the change document does not decide {ids}",
                             question=f"How should {ids} behave after \"{record.title}\"?")  # fmt: skip
    if unlinked and not reached:
        return RouteDecision(**base, route="ask_human",
                             reason=f"nothing links {', '.join(unlinked)} to the scenarios",
                             question=f"Which operations does \"{record.title}\" affect?")  # fmt: skip
    changed = _changed(record)
    if lists["invalidated"] or changed:
        why = (f"{len(lists['invalidated'])} scenario(s) no longer hold" if lists["invalidated"]
               else f"behaviour changes at {', '.join(changed)}")  # fmt: skip
        return RouteDecision(**base, route="generate_delta", reason=why,
                             delta_focus=_focus_candidates(record, impact))  # fmt: skip
    return RouteDecision(**base, route="rerun_only",
                         reason="no behavioural change; re-running the reached scenarios is enough")  # fmt: skip


# ------------------------------------------------------------------ manager


def load_router_prompt() -> str:
    return (AGENT_DIR / "router_prompt.md").read_text(encoding="utf-8")


def build_route_tool(focus: list[str]) -> dict[str, Any]:
    focus_items: dict[str, Any] = {"type": "string"}
    if focus:
        focus_items["enum"] = focus
    return {
        "name": ROUTE_TOOL,
        "description": "Record the route for this change. It is the only way to answer.",
        "strict": True,
        "input_schema": {
            "type": "object", "additionalProperties": False,
            "required": ["route", "reason", "question", "delta_focus"],
            "properties": {
                "route": {"type": "string", "enum": list(ROUTES)},
                "reason": {"type": "string"},
                "question": {"type": "string", "description": '"" unless the route is ask_human.'},
                "delta_focus": {"type": "array", "items": focus_items,
                                "description": "For generate_delta: the changed elements new cases target."},
            },
        },
    }  # fmt: skip


def _removed(record: ChangeRecord) -> frozenset[str]:
    return frozenset(i.element for i in record.items if i.change == "removed" and i.element)


def _validate(data: dict[str, Any], removed: frozenset[str] = frozenset(),
              focus: tuple[str, ...] = ()) -> dict[str, Any]:  # fmt: skip
    if data["route"] == "ask_human" and not data["question"].strip():
        raise ValueError("ask_human needs the question the person must answer")
    if data["route"] == "generate_delta" and not data["delta_focus"]:
        raise ValueError("generate_delta needs at least one element in delta_focus")
    callable_left = [f for f in focus if f not in removed]
    if data["route"] == "generate_delta" and callable_left and set(data["delta_focus"]) <= removed:
        # M7-T0: a removed element alone leaves a03 nothing to call, and its focus check
        # would then pass silently (callable_names is empty).
        raise ValueError("delta_focus holds only removed elements, which no request can call; "
                         f"add what replaces them or still depends on them: {', '.join(callable_left)}")
    return data


def render_router_input(record: ChangeRecord, impact: ImpactRecord) -> str:
    diff = "\n".join(f"- {i.change} {i.element}: {json.dumps(i.before)} -> {json.dumps(i.after)}"
                     for i in record.items) or "(none: the document is the whole change)"  # fmt: skip
    rows = [f"- {s.id}: {s.label} ({s.decided_by}) — {s.reason}"
            for s in impact.scenarios if s.label != "untouched"]  # fmt: skip
    counts = ", ".join(f"{k}={v}" for k, v in impact.counts().items())
    return (
        f"Change ({record.kind}):\n"
        + fence("change_document", record.document, title=record.title) + "\n\n"
        f"Typed diff:\n{diff}\n\nImpact ({impact.mode}): {counts}\n"
        + ("\n".join(rows) or "(no scenario reached)") + "\n"
        + f"Unreached changed elements: {', '.join(impact.unreached) or 'none'}\n"
    )


def route_by_manager(
    record: ChangeRecord, impact: ImpactRecord, *, client: Any | None = None,
    model: str = DEFAULT_MANAGER_MODEL,
) -> RouteDecision:  # fmt: skip
    if suspect := _suspect_route(record, impact, "manager"):
        return suspect
    focus = _focus_candidates(record, impact)
    result = structured_call(
        system=load_router_prompt(), user=render_router_input(record, impact),
        tool=build_route_tool(focus), client=client, model=model,
        validate=lambda d: _validate(d, _removed(record), tuple(focus)),
        max_tokens=4096, effort=ROUTER_EFFORT,
    )  # fmt: skip
    d = result.data
    return RouteDecision(
        change=record.id, router="manager", route=d["route"], reason=d["reason"],
        question=d["question"] or None,
        delta_focus=sorted(set(d["delta_focus"])) if d["route"] == "generate_delta" else [],
        model=model, usage=result.usage.as_dict(), **_lists(impact),
    )  # fmt: skip


def route_change(
    record: ChangeRecord, impact: ImpactRecord, *, router: str = "rules", client: Any | None = None,
    model: str = DEFAULT_MANAGER_MODEL,
) -> RouteDecision:  # fmt: skip
    if router == "rules":
        return route_by_rules(record, impact)
    if router == "manager":
        return route_by_manager(record, impact, client=client, model=model)
    raise ValueError(f"unknown router {router!r}; use rules or manager")
