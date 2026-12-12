"""Feature flags and scheduled jobs as `config_key` nodes (M8-T9, ADR 0051).

Both are configuration that decides behaviour, so neither needs a node type of its
own: a flag is `config_key:flag.<name>` with `kind: flag`, a job is
`config_key:cron.<name>` with `kind: cron`. Like a settings key, a node's `value` is
what its file says, so a change to it is a `config` change item; and like a settings
key, the source states no edge: which operation a flag or a job governs is inferred
(the impact model's `governs`, ADR 0028).

Flags, from a YAML or JSON file with a top-level `flags:` (or `features:`) mapping:
- flagd / OpenFeature style — `{state, variants, defaultVariant}`: `enabled` is
  `state == ENABLED`, `default` is the default variant's value;
- plain — `name: true | false | <value>`: the value is the default.

Jobs, from any of:
- a crontab (`m h dom mon dow command`, or `@daily command`); a job is named by a
  `# name: <job>` comment on the line above, else by its command;
- Kubernetes `kind: CronJob` documents (`metadata.name`, `spec.schedule`);
- a YAML or JSON file with a top-level `schedules:` (or `jobs:`) mapping of
  `name: {schedule | cron, command, …}`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import yaml

from ecvt.graph import Graph, Source, pointer

_FLAG_KEYS = ("flags", "features")
_JOB_KEYS = ("schedules", "jobs")
_CRON_LINE = re.compile(r"^\s*(?P<when>@\w+|(?:\S+\s+){4}\S+)\s+(?P<command>\S.*?)\s*$")
_CRON_FIELD = re.compile(r"^[\d*/,\-A-Za-z?LW#]+$")
_ENV_LINE = re.compile(r"^\s*[A-Za-z_]\w*\s*=")
_NAME_COMMENT = re.compile(r"^\s*#\s*name\s*:\s*(?P<name>\S.*?)\s*$", re.IGNORECASE)


def _load(path: Path) -> list[Any]:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        return [json.loads(text)]
    return [d for d in yaml.safe_load_all(text) if d is not None]


def _free(graph: Graph, base: str) -> str:
    """`base`, or `base_2`, `base_3`, … when another file (or job) already took it:
    two definitions of one name are both kept, never merged silently."""
    name, n = base, 1
    while f"config_key:{name}" in graph.nodes:
        n += 1
        name = f"{base}_{n}"
    return name


def _slug(text: str) -> str:
    return re.sub(r"[^\w.-]+", "_", text.strip()).strip("_")[:80] or "job"


class FlagAdapter:
    """Each flag of a flags file as `config_key:flag.<name>`."""

    def __init__(self, path: str | Path, *, root: str | Path | None = None, source_id: str = "flags"):
        self.path, self.root, self.source_id = Path(path), root, source_id
        docs = _load(self.path)
        data = docs[0] if docs else {}
        key = next((k for k in _FLAG_KEYS if isinstance(data, dict) and k in data), None)
        if key is None or not isinstance(data[key], dict):
            raise ValueError(f"{path}: a flags file has a top-level `flags:` mapping")
        self.key, self.flags = key, data[key]

    def emit(self, graph: Graph) -> None:
        graph.add_source(Source.of_file(self.source_id, "flags", self.path, self.root))
        for name in sorted(self.flags, key=str):
            spec = self.flags[name]
            attrs: dict[str, Any] = {"kind": "flag"}
            if isinstance(spec, dict) and ("state" in spec or "defaultVariant" in spec):
                attrs["enabled"] = str(spec.get("state", "ENABLED")).upper() == "ENABLED"
                attrs["default"] = (spec.get("variants") or {}).get(spec.get("defaultVariant"))
            elif not isinstance(spec, dict | list):
                attrs["default"] = spec
            nid = graph.add_node("config_key", _free(graph, f"flag.{name}"), source=self.source_id,
                                 pointer=pointer(self.key, str(name)), **attrs)  # fmt: skip
            graph.nodes[nid].attrs["value"] = spec


def crontab_jobs(text: str) -> list[dict[str, Any]]:
    """The jobs of a crontab, in file order, each with its line."""
    jobs, name = [], None
    for n, line in enumerate(text.splitlines(), 1):
        named = _NAME_COMMENT.match(line)
        if named:
            name = named["name"]
            continue
        if not line.strip() or line.lstrip().startswith("#") or _ENV_LINE.match(line):
            name = None if not line.strip() else name
            continue
        m = _CRON_LINE.match(line)
        if not m or not (m["when"].startswith("@") or all(_CRON_FIELD.match(f) for f in m["when"].split())):
            raise ValueError(f"line {n}: not a crontab line: {line.strip()[:60]!r}")
        jobs.append({"name": name or _slug(m["command"].split(">")[0]), "schedule": " ".join(m["when"].split()),
                     "command": m["command"], "line": n})  # fmt: skip
        name = None
    return jobs


class CronAdapter:
    """Each scheduled job of a crontab, a Kubernetes CronJob file or a `schedules:`
    file as `config_key:cron.<name>`."""

    def __init__(self, path: str | Path, *, root: str | Path | None = None, source_id: str = "schedules"):
        self.path, self.root, self.source_id = Path(path), root, source_id
        self.jobs = self._read()

    def _read(self) -> list[dict[str, Any]]:
        if self.path.suffix.lower() not in (".yaml", ".yml", ".json"):
            return [{**j, "pointer": pointer("lines", str(j.pop("line")))}
                    for j in crontab_jobs(self.path.read_text(encoding="utf-8"))]  # fmt: skip
        jobs = []
        for i, doc in enumerate(_load(self.path)):
            if isinstance(doc, dict) and doc.get("kind") == "CronJob":
                spec = doc.get("spec") or {}
                pod = (((spec.get("jobTemplate") or {}).get("spec") or {}).get("template") or {}).get("spec") or {}
                box = (pod.get("containers") or [{}])[0]
                command = " ".join(str(x) for x in (box.get("command") or []) + (box.get("args") or []))
                jobs.append({"name": (doc.get("metadata") or {}).get("name") or f"cronjob_{i + 1}",
                             "schedule": spec.get("schedule"), "command": command or box.get("image"),
                             "pointer": pointer("documents", str(i), "spec", "schedule")})  # fmt: skip
                continue
            key = next((k for k in _JOB_KEYS if isinstance(doc, dict) and k in doc), None)
            if key is None:
                continue
            for name, spec in (doc[key] or {}).items():
                spec = spec if isinstance(spec, dict) else {"schedule": spec}
                jobs.append({"name": str(name), "schedule": spec.get("schedule") or spec.get("cron"),
                             "command": spec.get("command"), "pointer": pointer(key, str(name))})  # fmt: skip
        if not jobs:
            raise ValueError(f"{self.path}: no job (a crontab, `kind: CronJob`, or a top-level `schedules:`)")
        return jobs

    def emit(self, graph: Graph) -> None:
        graph.add_source(Source.of_file(self.source_id, "schedules", self.path, self.root))
        for job in self.jobs:
            nid = graph.add_node("config_key", _free(graph, f"cron.{_slug(str(job['name']))}"),
                                 source=self.source_id, pointer=job["pointer"],
                                 kind="cron", schedule=job["schedule"])  # fmt: skip
            graph.nodes[nid].attrs["value"] = {"schedule": job["schedule"], "command": job["command"]}


def runtime_config_adapters(flags: list[str | Path] | None, schedules: list[str | Path] | None,
                            root: str | Path | None = None) -> list[Any]:  # fmt: skip
    """The adapters for a project's flag and schedule files, with distinct source ids."""
    out: list[Any] = []
    for kind, cls, paths in (("flags", FlagAdapter, flags), ("schedules", CronAdapter, schedules)):
        for i, p in enumerate(paths or []):
            out.append(cls(p, root=root, source_id=kind if len(paths) == 1 else f"{kind}_{i + 1}"))
    return out


__all__ = ["CronAdapter", "FlagAdapter", "crontab_jobs", "runtime_config_adapters"]
