"""a01 Manager, change router (M5-T4a, ADR 0043): what to do with a change once its
impact is known — re-run, generate a delta, or ask a person.

Input: the typed change record (`ecvt.changes`, M5-T3) and the impact answer
(`ecvt.impact`, M5-T4). Output: `route.json` — the route, the reason, and the lists
the next stages act on:

- `rerun_only` — re-run the `rerun` scenarios; nothing new is needed.
- `generate_delta` — also generate new edge cases focused on `delta_focus` (a03's
  delta mode, M5-T5), replacing the `invalidated` scenarios.
- `ask_human` — stop and ask `question`; the `ambiguous` scenarios wait on it.

Code routes (`rules`): a change whose document has lines written to a model
(`impact.suspect`, ADR 0030) goes to a person before anything else; so does a change
nothing links to the system. Invalidated scenarios or any behavioural change call for
a delta; otherwise a re-run is enough.

Whether a person must decide is the one question code cannot read; the impact mapper's
`ambiguous` label answers it. Two model answers were tried and removed:
- the model router (`manager`), M7-T0: it tied a constant `generate_delta` and never
  asked a person (ADR 0043);
- the open-case check (`rules+check`), M7-B: one capped call that named a case the
  document left open. It found the one open change every time, but asked a person on
  changes the rules routed right, and lost to the rules and the constant (ADR 0053).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ecvt.changes import ChangeRecord
from ecvt.impact import ImpactRecord

AGENT_DIR = Path(__file__).resolve().parent
SCHEMA_VERSION = "1.0"
ROUTES = ("rerun_only", "generate_delta", "ask_human")
Route = Literal["rerun_only", "generate_delta", "ask_human"]
BEHAVIOURAL = ("added", "removed", "renamed", "changed", "type", "required", "enum", "value", "default",
               "primary_key", "unique", "reference", "check")  # fmt: skip
Router = Literal["rules", "rules+check"]  # rules+check: read only, a route.json before ADR 0053


class RouteDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = SCHEMA_VERSION
    change: str
    router: Router
    route: Route
    reason: str
    question: str | None = None
    delta_focus: list[str] = Field(default_factory=list, description="Elements new cases target.")
    rerun: list[str] = Field(default_factory=list)
    invalidated: list[str] = Field(default_factory=list)
    ambiguous: list[str] = Field(default_factory=list)
    open_cases: list[dict[str, str]] = Field(default_factory=list, description="Before ADR 0053: cases the check found open.")
    check: str | None = Field(default=None, description="Before ADR 0053: what the open-case check did.")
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


def _code_route(record: ChangeRecord, impact: ImpactRecord, router: Router) -> RouteDecision:
    if suspect := _suspect_route(record, impact, router):
        return suspect
    lists = _lists(impact)
    reached = any(s.label != "untouched" for s in impact.scenarios)
    unlinked = _unlinked(record, impact)
    base = {"change": record.id, "router": router, **lists}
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


def route_by_rules(record: ChangeRecord, impact: ImpactRecord) -> RouteDecision:
    """Code alone ($0): the impact's `ambiguous` scenarios go to a person."""
    return _code_route(record, impact, "rules")


def route_change(record: ChangeRecord, impact: ImpactRecord, *, router: str = "rules") -> RouteDecision:
    if router == "rules":
        return route_by_rules(record, impact)
    raise ValueError(f"unknown router {router!r}; use rules (ADR 0053 removed rules+check, "
                     "ADR 0043 removed manager)")  # fmt: skip
