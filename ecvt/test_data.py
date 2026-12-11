"""Test-data lifecycle: what a run creates on a target, how it is named, and that it is
gone at the end (M8-T5).

A target declares the contract in `ecvt.yaml`, under its `target` source:

    test_data:
      prefix: ecvt-                 # every created name starts with <prefix><run tag>-
      name_fields: [owner, name]    # body fields that carry a name
      resources:
        - create: POST /accounts    # a 2xx answer to this creates one resource
          id: id                    # where its id is in the response
          delete: DELETE /accounts/{id}
          verify: GET /accounts/{id}  # after the delete: 404 / 410 means gone
      required: false               # true: a run that leaves data behind exits non-zero

The run then:

1. **stamps** each name field in setup and action bodies with `<prefix><run tag>-`, so
   anything the run made is findable even if cleanup fails;
2. **records** every resource a matching step created (`ExecutionRecord.created`);
3. **tears down** each scenario right after its probes: the scenario's own `teardown`
   steps, then a delete per created resource, newest first (`ExecutionRecord.teardown`);
4. **verifies** at the end of the run that every created resource answers `gone`, and
   writes `cleanup.json`: created, deleted, verified, and what is left with the reason.

Without a contract nothing is stamped or deleted; `cleanup.json` still says how many
writes the run made, so data left behind is never silent. Domain-agnostic: the paths,
fields and statuses come from the target's file, never from code (rule 5).
"""

from __future__ import annotations

import json
import re
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ecvt.schema import HttpMethod, HttpStep, Scenario

CLEANUP_FILE = "cleanup.json"
PLACEHOLDER = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")
WRITE_METHODS = {HttpMethod.POST, HttpMethod.PUT, HttpMethod.PATCH, HttpMethod.DELETE}


def _endpoint(text: str) -> tuple[str, str]:
    parts = text.split(None, 1)
    if len(parts) != 2 or parts[0].upper() not in HttpMethod.__members__ or not parts[1].startswith("/"):
        raise ValueError(f"expected 'METHOD /path', got {text!r}")
    return parts[0].upper(), parts[1]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ResourceRule(_Model):
    create: str
    id: str = "id"
    delete: str
    verify: str | None = None  # default: GET on the delete path
    gone_status: list[int] = Field(default_factory=lambda: [404, 410])

    @field_validator("create", "delete", "verify")
    @classmethod
    def check_endpoint(cls, v: str | None) -> str | None:
        if v is not None:
            _endpoint(v)
        return v

    @model_validator(mode="after")
    def check_placeholder(self) -> ResourceRule:
        for text in (self.delete, self.verify or ""):
            names = set(PLACEHOLDER.findall(text))
            if names - {"id"}:
                raise ValueError(f"{text!r}: only {{id}} can be filled in, not {sorted(names - {'id'})}")
        if "{id}" not in self.delete:
            raise ValueError(f"{self.delete!r} must name the resource with {{id}}")
        return self

    def matches(self, step: HttpStep) -> bool:
        method, path = _endpoint(self.create)
        return step.method.value == method and _shape(step.path) == _shape(path)

    def step(self, kind: str, rid: Any, n: int) -> HttpStep:
        method, path = _endpoint(self.delete if kind == "delete" else (self.verify or f"GET {_endpoint(self.delete)[1]}"))
        return HttpStep(name=f"{kind}_{n}", method=HttpMethod(method), path=path.replace("{id}", str(rid)))


def _shape(path: str) -> str:
    """/accounts/{a}/x and /accounts/{b}/x are one endpoint."""
    return PLACEHOLDER.sub("{}", path.rstrip("/") or "/")


class TestDataContract(_Model):
    __test__ = False  # not a pytest class

    prefix: str = "ecvt-"
    name_fields: list[str] = Field(default_factory=list)
    resources: list[ResourceRule] = Field(default_factory=list)
    required: bool = False

    @field_validator("prefix")
    @classmethod
    def check_prefix(cls, v: str) -> str:
        if not re.fullmatch(r"[a-z][a-z0-9_-]{1,15}", v):
            raise ValueError("prefix: 2-16 lowercase letters, digits, '-' or '_', starting with a letter")
        return v

    def rule_for(self, step: HttpStep) -> ResourceRule | None:
        return next((r for r in self.resources if r.matches(step)), None)


@dataclass
class TestDataRun:
    """One run's lifecycle: the contract (or None), the run tag, and the report."""

    __test__ = False

    contract: TestDataContract | None = None
    tag: str = field(default_factory=lambda: secrets.token_hex(3))
    report: dict[str, Any] | None = None

    @property
    def stamp_prefix(self) -> str:
        return f"{self.contract.prefix}{self.tag}-" if self.contract else ""

    def stamp(self, scenario: Scenario) -> Scenario:
        """The scenario with every name field in setup / action bodies prefixed."""
        if self.contract is None or not self.contract.name_fields:
            return scenario
        fields, prefix = set(self.contract.name_fields), self.stamp_prefix

        def body(value: Any) -> Any:
            if isinstance(value, dict):
                return {k: (prefix + v if k in fields and isinstance(v, str) and not v.startswith(prefix)
                            and not PLACEHOLDER.fullmatch(v) else body(v)) for k, v in value.items()}  # fmt: skip
            if isinstance(value, list):
                return [body(v) for v in value]
            return value

        def step(s: HttpStep) -> HttpStep:
            return s.model_copy(update={"body": body(s.body)}) if s.body else s

        return scenario.model_copy(update={"setup": [step(s) for s in scenario.setup], "action": step(scenario.action)})

    def created_by(self, step: HttpStep, result: Any) -> list[dict[str, Any]]:
        """The resource a step created, if the contract knows its endpoint."""
        if self.contract is None or result.status_code is None or not 200 <= result.status_code < 300:
            return []
        rule = self.contract.rule_for(step)
        if rule is None:
            return []
        rid = _dig(result.response_json, rule.id)
        if rid is None:
            return [{"create": rule.create, "id": None, "step": step.name,
                     "problem": f"no '{rule.id}' in the response; cannot delete it"}]  # fmt: skip
        return [{"create": rule.create, "id": rid, "step": step.name}]

    def teardown_steps(self, scenario: Scenario, created: list[dict[str, Any]]) -> list[HttpStep]:
        """The scenario's own teardown, then one delete per resource, newest first."""
        steps = list(scenario.teardown)
        if self.contract is not None:
            for n, item in enumerate(reversed(created), 1):
                rule = next(r for r in self.contract.resources if r.create == item["create"])
                if item["id"] is not None:
                    steps.append(rule.step("delete", item["id"], n))
        return steps

    def verify_steps(self, created: list[dict[str, Any]]) -> list[tuple[dict[str, Any], HttpStep, ResourceRule]]:
        out = []
        for n, item in enumerate(created, 1):
            rule = next(r for r in self.contract.resources if r.create == item["create"])  # type: ignore[union-attr]
            if item["id"] is not None:
                out.append((item, rule.step("verify", item["id"], n), rule))
        return out


ACTIVE: TestDataRun | None = None
"""This process's run lifecycle, for the Manager's a05 runner (one run per process)."""


def activate(lifecycle: TestDataRun | None) -> TestDataRun | None:
    global ACTIVE  # one run per process
    ACTIVE = lifecycle
    return lifecycle


def _dig(payload: Any, dotted: str) -> Any:
    current = payload
    for part in dotted.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            return None
    return current


def writes_without_contract(records: list[Any]) -> int:
    """2xx answers to write requests in setup / action: what may be left behind."""
    return sum(1 for r in records for s in (*r.setup, *r.actions)
               if s.status_code is not None and 200 <= s.status_code < 300
               and s.endpoint.split(" ", 1)[0] in {m.value for m in WRITE_METHODS})  # fmt: skip


def write_report(run_dir: str | Path, report: dict[str, Any]) -> Path:
    path = Path(run_dir) / CLEANUP_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=1, sort_keys=True, default=str) + "\n", encoding="utf-8")
    return path


def summary(report: dict[str, Any]) -> str:
    if not report.get("contract"):
        return (f"test data: no contract in ecvt.yaml; {report['writes']} successful writes were not "
                "cleaned up (setup/ecvt-yaml.md, test_data)")  # fmt: skip
    left = len(report["leftover"])
    return (f"test data: {report['created']} created ({report['prefix']}…), {report['deleted']} deleted, "
            f"{report['verified']} verified gone" + (f", {left} LEFT" if left else ""))
