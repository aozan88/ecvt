"""Regression Agent — what a change did to the existing tests, observed (M5-T6, ADR 0017).

Code plus one optional model step:

- **Code (always):** the same frozen scenario set is replayed on the system before
  and after the change (two `ecvt run --scenarios` directories). Per scenario, a07
  compares the verdict and what was observed — the action's status codes and the
  probes' responses, with run-specific ids replaced by their binding names so two
  runs compare. It reports what newly fails, what newly passes, and what only
  responds differently, and raises an alarm when anything newly fails.
- **Against the prediction:** given the impact answer (M5-T4), each scenario's label
  meets its observation: a scenario predicted `untouched` that changed is a miss the
  mapper should learn from; one predicted `rerun` that did not change is cost spent.
- **Model (`explain`, opt-in):** one strict call says, in words, why the observed
  changes happened, given the change document and the before/after observations.
  The decision whether something regressed is never the model's.

Same scenarios on both sides, so a changed verdict is the system's change, not the
generator's draw (ADR 0017). A replay is not free of noise: a race can resolve either
way twice on one version; `concurrency > 1` scenarios are flagged as such.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ecvt.llm import DEFAULT_SUBAGENT_MODEL, structured_call
from ecvt.results import ExecutionRecord, read_executions_jsonl
from ecvt.schema import Scenario, read_scenarios_jsonl
from ecvt.scoring import ScenarioScore, read_scores_jsonl
from ecvt.untrusted import fence

AGENT_DIR = Path(__file__).resolve().parent
SCHEMA_VERSION = "1.0"
EXPLAIN_TOOL = "regression_explanation"
Change = Literal["unchanged", "newly_failing", "newly_passing", "verdict_changed", "observation_changed",
                 "only_before", "only_after"]  # fmt: skip
OBSERVED_CHANGES = ("newly_failing", "newly_passing", "verdict_changed", "observation_changed")


def load_system_prompt() -> str:
    return (AGENT_DIR / "system_prompt.md").read_text(encoding="utf-8")


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verdict: str
    action_statuses: list[int | None]
    probes: list[dict[str, Any]] = Field(default_factory=list)  # {name, status, body}


class ScenarioDiff(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    title: str = ""
    change: Change
    before: Observation | None = None
    after: Observation | None = None
    predicted: str | None = Field(default=None, description="The impact mapper's label, if given.")
    racy: bool = Field(default=False, description="concurrency > 1: may differ run to run.")
    why: str | None = None


class RegressionReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = SCHEMA_VERSION
    change: str | None = None
    before_run: str
    after_run: str
    alarm: bool
    counts: dict[str, int]
    agreement: dict[str, dict[str, int]] = Field(
        default_factory=dict, description="Predicted label -> {changed, unchanged}."
    )
    summary: str | None = None
    model: str | None = None
    usage: dict[str, Any] | None = None
    scenarios: list[ScenarioDiff]

    def ids(self, change: str) -> list[str]:
        return [s.id for s in self.scenarios if s.change == change]

    def write(self, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(
            self.model_dump(mode="json"), indent=1, sort_keys=True, ensure_ascii=False
        )
        path.write_text(text + "\n", encoding="utf-8")
        return path


# ------------------------------------------------------------------ observing


def _neutral(value: Any, bindings: dict[str, str]) -> Any:
    """A response with run-specific values (the ids a run bound) replaced by their
    names, so the same state reads the same in two runs."""
    if isinstance(value, dict):
        return {k: _neutral(v, bindings) for k, v in value.items()}
    if isinstance(value, list):
        return [_neutral(v, bindings) for v in value]
    if isinstance(value, str):
        for name, bound in sorted(bindings.items(), key=lambda kv: -len(str(kv[1]))):
            if bound and str(bound) in value:
                value = value.replace(str(bound), "{" + name + "}")
    return value


def observe(score: ScenarioScore, record: ExecutionRecord | None) -> Observation:
    if record is None:
        return Observation(verdict=score.verdict.value, action_statuses=[])
    probes = [{"name": p.name, "status": p.status_code,
               "body": _neutral(p.response_json if p.response_json is not None else p.response_text,
                                record.bindings)}
              for p in record.probes]  # fmt: skip
    return Observation(
        verdict=score.verdict.value, action_statuses=record.action_statuses, probes=probes
    )


def load_run(run_dir: str | Path) -> dict[str, Observation]:
    run_dir = Path(run_dir)
    records = {r.scenario_id: r for r in read_executions_jsonl(run_dir / "executions.jsonl")}
    return {s.scenario_id: observe(s, records.get(s.scenario_id))
            for s in read_scores_jsonl(run_dir / "scores.jsonl")}  # fmt: skip


def _classify(before: Observation | None, after: Observation | None) -> str:
    if after is None:
        return "only_before"
    if before is None:
        return "only_after"
    if before.verdict != after.verdict:
        if before.verdict == "pass" and after.verdict == "fail":
            return "newly_failing"
        if before.verdict == "fail" and after.verdict == "pass":
            return "newly_passing"
        return "verdict_changed"
    if before != after:
        return "observation_changed"
    return "unchanged"


# ------------------------------------------------------------------ the diff


def diff_observations(
    before: dict[str, Observation], after: dict[str, Observation], *, impact: dict[str, Any] | None = None,
    titles: dict[str, str] | None = None, racy: set[str] | None = None, change: str | None = None,
    before_run: str = "", after_run: str = "",
) -> RegressionReport:  # fmt: skip
    """The diff itself, on observations already read: per scenario a class, the alarm,
    and — given the impact answer — each prediction against what was observed."""
    titles, racy = titles or {}, racy or set()
    predicted = {s["id"]: s["label"] for s in (impact or {}).get("scenarios", [])}
    diffs = [
        ScenarioDiff(id=sid, title=titles.get(sid, ""), change=_classify(before.get(sid), after.get(sid)),
                     before=before.get(sid), after=after.get(sid), predicted=predicted.get(sid), racy=sid in racy)
        for sid in sorted(set(before) | set(after))
    ]  # fmt: skip
    counts: dict[str, int] = {}
    for d in diffs:
        counts[d.change] = counts.get(d.change, 0) + 1
    agreement: dict[str, dict[str, int]] = {}
    if impact:
        for d in diffs:
            if d.predicted is None or d.change in ("only_before", "only_after"):
                continue
            cell = agreement.setdefault(d.predicted, {"changed": 0, "unchanged": 0})
            cell["changed" if d.change in OBSERVED_CHANGES else "unchanged"] += 1
    return RegressionReport(
        change=change or (impact or {}).get("change"), before_run=before_run, after_run=after_run,
        alarm=counts.get("newly_failing", 0) > 0, counts=dict(sorted(counts.items())),
        agreement=dict(sorted(agreement.items())), scenarios=diffs,
    )  # fmt: skip


def diff_runs(
    before_run: str | Path, after_run: str | Path, *, impact: dict[str, Any] | None = None,
    scenarios: list[Scenario] | None = None, change: str | None = None,
) -> RegressionReport:  # fmt: skip
    """Compare two replays of one scenario set. `impact` is an impact.json as a dict;
    `scenarios` (default: the before run's scenarios.jsonl) supplies titles."""
    if scenarios is None and (Path(before_run) / "scenarios.jsonl").exists():
        scenarios = read_scenarios_jsonl(Path(before_run) / "scenarios.jsonl")
    return diff_observations(
        load_run(before_run), load_run(after_run), impact=impact, change=change,
        titles={s.id: s.title for s in scenarios or []},
        racy={s.id for s in scenarios or [] if s.concurrency > 1},
        before_run=str(before_run), after_run=str(after_run),
    )  # fmt: skip


# ------------------------------------------------------------------ the one model step


def build_explain_tool(ids: list[str]) -> dict[str, Any]:
    return {
        "name": EXPLAIN_TOOL,
        "description": "Explain the observed changes. It is the only way to answer.",
        "strict": True,
        "input_schema": {
            "type": "object", "additionalProperties": False, "required": ["summary", "scenarios"],
            "properties": {
                "summary": {"type": "string"},
                "scenarios": {"type": "array", "items": {
                    "type": "object", "additionalProperties": False, "required": ["id", "why"],
                    "properties": {"id": {"type": "string", "enum": ids}, "why": {"type": "string"}}}},
            },
        },
    }  # fmt: skip


def explain(
    report: RegressionReport, *, document: str, client: Any | None = None,
    model: str = DEFAULT_SUBAGENT_MODEL,
) -> RegressionReport:  # fmt: skip
    """Ask once why the observed changes happened. Returns the report with `why` per
    changed scenario and a `summary`; a report with no change makes no call."""
    changed = [d for d in report.scenarios if d.change in OBSERVED_CHANGES]
    if not changed:
        return report.model_copy(update={"summary": "No scenario changed between the two runs."})
    ids = [d.id for d in changed]

    def validate(data: dict[str, Any]) -> dict[str, Any]:
        got = sorted(x["id"] for x in data["scenarios"])
        if got != sorted(ids):
            raise ValueError(f"explain each changed scenario exactly once: {', '.join(ids)}")
        return data

    blocks = [json.dumps({"id": d.id, "title": d.title, "change": d.change, "racy": d.racy,
                          "before": d.before.model_dump() if d.before else None,
                          "after": d.after.model_dump() if d.after else None}, ensure_ascii=False)
              for d in changed]  # fmt: skip
    user = (fence("change_document", document) + "\n\nThe same scenarios were replayed before and "
            f"after the change. {len(changed)} changed:\n" + fence("observations", "\n".join(blocks)))  # fmt: skip
    result = structured_call(system=load_system_prompt(), user=user, tool=build_explain_tool(ids),
                             validate=validate, client=client, model=model, max_tokens=8192)  # fmt: skip
    why = {x["id"]: x["why"] for x in result.data["scenarios"]}
    scenarios = [d.model_copy(update={"why": why.get(d.id)}) for d in report.scenarios]
    return report.model_copy(update={"scenarios": scenarios, "summary": result.data["summary"],
                                     "model": model, "usage": result.usage.as_dict()})  # fmt: skip
