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

Whether a person must decide is the one question code cannot read, and the impact
mapper's `ambiguous` label answered it badly (M7-T0: asked on c1, c6, c7, c8 in 2–4 of
10 runs, on c3, the one open change, in 2). `rules+check` (the default with a model)
asks it once, on its own: one call, the open-case check, reads the document and the
reached scenarios and names any case the document leaves open, quoting the rule.
A person is asked only for a named, quoted open case; otherwise the route is code's.
The call is priced before it is made and skipped above `router.max_usd`
(ecvt-settings.yaml); skipped or failed, the rules decide as before.

M7-T0 removed the model router (`manager`): it tied a constant `generate_delta` and
never asked a person (ADR 0043).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ecvt.changes import ChangeRecord
from ecvt.impact import ImpactRecord, _closest
from ecvt.llm import DEFAULT_SUBAGENT_MODEL, StructuredCallError, _load_pricing, structured_call
from ecvt.rule_changes import unmark
from ecvt.untrusted import data_rule, fence

AGENT_DIR = Path(__file__).resolve().parent
SCHEMA_VERSION = "1.0"
OPEN_TOOL = "open_cases"
OPEN_MAX_TOKENS = 2048
CHECK_ATTEMPTS = 3
MAX_USD = 0.01  # default cap of one open-case check (router.max_usd)
ROUTES = ("rerun_only", "generate_delta", "ask_human")
Route = Literal["rerun_only", "generate_delta", "ask_human"]
BEHAVIOURAL = ("added", "removed", "renamed", "changed", "type", "required", "enum", "value", "default",
               "primary_key", "unique", "reference", "check")  # fmt: skip
Router = Literal["rules", "rules+check"]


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
    open_cases: list[dict[str, str]] = Field(default_factory=list, description="Cases the check found open.")
    check: str | None = Field(default=None, description="What the open-case check did: asked, skipped (why), failed.")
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


def _code_route(record: ChangeRecord, impact: ImpactRecord, router: Router,
                ambiguous_asks: bool = True) -> RouteDecision:  # fmt: skip
    if suspect := _suspect_route(record, impact, router):
        return suspect
    lists = _lists(impact)
    reached = any(s.label != "untouched" for s in impact.scenarios)
    unlinked = _unlinked(record, impact)
    base = {"change": record.id, "router": router, **lists}
    if lists["ambiguous"] and ambiguous_asks:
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


# ------------------------------------------------------------------ open-case check


OPEN_SYSTEM = """\
You check whether a change document settles every test scenario it reaches, so that
a person is asked only when the document leaves a case open.

You get the change document as it was communicated, the typed diff code took from
the contract or settings, and the scenarios the change reaches. For each scenario,
exactly once:
- decided: the document's words, read with ordinary care, fix what the system must
  now do for this scenario's requests — or the change leaves them alone. Most
  scenarios are decided.
- open: a rule of the document could apply to this scenario's requests, but the
  document neither includes nor excludes the scenario's particular case, so the test
  cannot be rewritten without asking. Name that case in one sentence (`case`) and
  quote, verbatim, the rule that leaves it open (`quote`).

Do not call a case open because the document is brief or because you would like more
detail: only when two reasonable readings of it give the scenario different outcomes.
`case` and `quote` are "" for decided.

{RULES}
"""


def _open_tool(ids: list[str]) -> dict[str, Any]:
    text = {"type": "string"}
    return {
        "name": OPEN_TOOL,
        "description": "Return one verdict per scenario.",
        "strict": True,
        "input_schema": {
            "type": "object", "additionalProperties": False, "required": ["scenarios"],
            "properties": {"scenarios": {"type": "array", "items": {
                "type": "object", "additionalProperties": False,
                "required": ["id", "verdict", "case", "quote", "reason"],
                "properties": {"id": {"type": "string", "enum": ids},
                               "verdict": {"type": "string", "enum": ["decided", "open"]},
                               "case": text, "quote": text, "reason": text}}}},
        },
    }  # fmt: skip


def _norm(text: str) -> str:
    return " ".join(text.replace("`", "").split()).lower()


def render_check_input(record: ChangeRecord, impact: ImpactRecord, scenarios: dict[str, Any]) -> tuple[list[str], str]:
    ids = sorted(s.id for s in impact.scenarios if s.label != "untouched" and s.id in scenarios)
    diff = "\n".join(f"- {i.change} {i.element}: {json.dumps(i.before)} -> {json.dumps(i.after)}"
                     for i in record.items) or "(none: the document is the whole change)"  # fmt: skip
    blocks = []
    for sid in ids:
        body = scenarios[sid].model_dump(mode="json", exclude_none=True, exclude={"traces"})
        blocks.append(f"### {sid}\n{json.dumps(body, ensure_ascii=False)}")
    user = (fence("change_document", record.document, title=record.title)
            + f"\n\nTyped diff:\n{diff}\n\nScenarios the change reaches ({len(ids)}):\n\n"
            + "\n\n".join(blocks))  # fmt: skip
    return ids, user


def estimate_usd(model: str, system: str, user: str, max_tokens: int = OPEN_MAX_TOKENS) -> float | None:
    """An upper bound before the call: about three characters a token in, the whole
    `max_tokens` out, uncached. None when the model has no price (the call is skipped)."""
    prices = _load_pricing().get(model)
    if not prices:
        return None
    tokens_in = (len(system) + len(user)) / 3
    return (tokens_in * float(prices.get("input", 0)) + max_tokens * float(prices.get("output", 0))) / 1_000_000


def route_with_check(
    record: ChangeRecord, impact: ImpactRecord, scenarios: dict[str, Any] | list[Any], *,
    client: Any | None = None, model: str = DEFAULT_SUBAGENT_MODEL, max_usd: float = MAX_USD,
) -> RouteDecision:  # fmt: skip
    """The rules, with the open-case check deciding whether a person is asked."""
    by_id = scenarios if isinstance(scenarios, dict) else {s.id: s for s in scenarios}
    plain = _code_route(record, impact, "rules+check")
    if impact.suspect or plain.route == "rerun_only" and not plain.ambiguous:
        return plain.model_copy(update={"check": "not needed"})
    if plain.route == "ask_human" and not plain.ambiguous:  # nothing links the change: code's call
        return plain.model_copy(update={"check": "not needed"})
    ids, user = render_check_input(record, impact, by_id)
    if not ids:
        return plain.model_copy(update={"check": "not needed: no reached scenario"})
    system = OPEN_SYSTEM.format(RULES=data_rule("change_document", "the change as it was communicated"))
    one = estimate_usd(model, system, user)
    cost = None if one is None else one * CHECK_ATTEMPTS  # every attempt may be spent
    if cost is None or cost > max_usd:
        why = "no price for the model" if cost is None else f"estimate ${cost:.4f} over router.max_usd ${max_usd}"
        return plain.model_copy(update={"check": f"skipped: {why}"})

    source = record.evidence_text()
    evidence = _norm(source)

    def validate(data: dict[str, Any]) -> dict[str, Any]:
        got = [x["id"] for x in data["scenarios"]]
        problems = [] if sorted(got) == ids else [f"one verdict per scenario: {', '.join(ids)}"]
        for x in data["scenarios"]:
            if x["verdict"] == "open" and not (x["case"].strip() and x["quote"].strip()):
                problems.append(f"{x['id']}: an open case needs its case and the rule's quote")
            elif x["verdict"] == "open" and _norm(unmark(x["quote"]).strip().strip("\"'“”")) not in evidence:
                closest = _closest(x["quote"], source)  # M7-B: the check paraphrased; show what to copy
                problems.append(f"{x['id']}: quote {x['quote']!r} is not in the change, verbatim"
                                + (f"; closest: {closest!r}" if closest else ""))
        if problems:
            raise ValueError("; ".join(problems))
        return data

    try:
        result = structured_call(system=system, user=user, tool=_open_tool(ids), validate=validate,
                                 client=client, model=model, max_tokens=OPEN_MAX_TOKENS,
                                 max_attempts=CHECK_ATTEMPTS)  # fmt: skip
    except StructuredCallError as exc:
        return plain.model_copy(update={"check": f"failed: {exc.explain(OPEN_TOOL)[:300]}", "model": model,
                                        "usage": exc.usage.as_dict()})  # fmt: skip
    found = [{"id": x["id"], "case": x["case"], "quote": x["quote"]}
             for x in result.data["scenarios"] if x["verdict"] == "open"]  # fmt: skip
    extra = {"check": "asked", "open_cases": found, "model": model, "usage": result.usage.as_dict()}
    if found:
        cases = "; ".join(f"{f['id']}: {f['case']}" for f in found)
        return plain.model_copy(update={**extra, "route": "ask_human", "delta_focus": [],
                                        "ambiguous": sorted({*plain.ambiguous, *(f["id"] for f in found)}),
                                        "reason": f"the document leaves open {cases}",
                                        "question": f"After \"{record.title}\": {cases}?"})  # fmt: skip
    settled = _code_route(record, impact, "rules+check", ambiguous_asks=False)
    note = (f"; the check finds {', '.join(plain.ambiguous)} settled by the document"
            if plain.ambiguous else "")  # fmt: skip
    return settled.model_copy(update={**extra, "reason": settled.reason + note})


def route_change(
    record: ChangeRecord, impact: ImpactRecord, *, router: str = "rules", scenarios: Any = None,
    client: Any | None = None, model: str = DEFAULT_SUBAGENT_MODEL, max_usd: float = MAX_USD,
) -> RouteDecision:  # fmt: skip
    if router == "rules":
        return route_by_rules(record, impact)
    if router == "rules+check":
        if scenarios is None:
            raise ValueError("rules+check reads the reached scenarios: pass scenarios")
        return route_with_check(record, impact, scenarios, client=client, model=model, max_usd=max_usd)
    raise ValueError(f"unknown router {router!r}; use rules or rules+check (ADR 0043 removed manager)")
