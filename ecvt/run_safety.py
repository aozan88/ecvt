"""Run safety: what a run may send to a target, how fast, and how to stop it (M8-T4).

Scenarios come from a model, so every request a run sends passes `RunSafety.check`
before it leaves (`ecvt.execution.run_step`):

- **Environment.** `dev | staging | prod`, from the target source in `ecvt.yaml`
  (or `ecvt run --environment`). In `prod` only GET / HEAD / OPTIONS go out. Writes
  in prod need an explicit `--allow-prod-writes "<reason>"`; the override is written
  to the run's `audit.jsonl` before the first request.
- **Host allowlist.** With a target in `ecvt.yaml`, `--base-url` must be that target's
  host or one of its `allowed_hosts` (loopback names count as one); every request is
  checked against the same list, so a plugin cannot reach another host.
- **Rate limit.** At most `rate_limit_per_s` requests per second across the run
  (defaults: dev none, staging 20, prod 5).
- **Kill switch.** While the kill file exists (default `<out-dir>/STOP`, or
  `ECVT_KILL_FILE`), no request is sent and no further scenario starts.

A refused request becomes a `StepResult` with `error_type` `refused` or `stopped`,
never an exception (ADR 0006), so the run still writes what it observed.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

ENVIRONMENTS = ("dev", "staging", "prod")
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
DEFAULT_RATE = {"dev": None, "staging": 20.0, "prod": 5.0}
KILL_ENV = "ECVT_KILL_FILE"
KILL_FILE = "STOP"


class RunRefused(PermissionError):
    """This request may not be sent (environment or host). Nothing left the machine."""


class RunStopped(RuntimeError):
    """The kill switch is on."""


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


@dataclass
class RunSafety:
    environment: str = "dev"
    base_url: str = ""
    allowed_hosts: frozenset[str] = frozenset()
    rate_per_s: float | None = None
    kill_file: Path | None = None
    prod_writes_reason: str | None = None
    _last: float = field(default=0.0, repr=False)
    _lock: asyncio.Lock | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if self.environment not in ENVIRONMENTS:
            raise ValueError(f"environment must be one of {', '.join(ENVIRONMENTS)}, got {self.environment!r}")
        if self.rate_per_s is not None and self.rate_per_s <= 0:
            raise ValueError("rate limit must be above 0 requests per second")
        if self.prod_writes_reason is not None and not self.prod_writes_reason.strip():
            raise ValueError("--allow-prod-writes needs a reason")
        hosts = {h.lower() for h in self.allowed_hosts}
        if self.base_url:
            hosts.add(host_of(self.base_url))
        self.allowed_hosts = frozenset(h for h in hosts if h)

    @property
    def methods(self) -> frozenset[str] | None:
        """The methods that may go out; None: any."""
        if self.environment == "prod" and self.prod_writes_reason is None:
            return SAFE_METHODS
        return None

    def stopped(self) -> bool:
        return self.kill_file is not None and self.kill_file.exists()

    def check(self, method: str, url: str) -> None:
        if self.stopped():
            raise RunStopped(f"kill switch on ({self.kill_file}); nothing sent")
        host = host_of(url)
        if self.allowed_hosts and host not in self.allowed_hosts:
            raise RunRefused(f"host {host or '?'} is not allowed for this run "
                             f"(allowed: {', '.join(sorted(self.allowed_hosts))})")  # fmt: skip
        allowed = self.methods
        if allowed is not None and method.upper() not in allowed:
            raise RunRefused(f"{method.upper()} refused: the target is prod, where only "
                             "GET / HEAD / OPTIONS go out (override: --allow-prod-writes REASON)")  # fmt: skip

    async def throttle(self) -> None:
        """Wait until the next request is within the rate limit."""
        if self.rate_per_s is None:
            return
        if self._lock is None:
            self._lock = asyncio.Lock()
        async with self._lock:
            gap = 1.0 / self.rate_per_s - (time.monotonic() - self._last)
            if gap > 0:
                await asyncio.sleep(gap)
            self._last = time.monotonic()

    def describe(self) -> str:
        methods = "any method" if self.methods is None else "/".join(sorted(self.methods))
        rate = f"≤ {self.rate_per_s:g}/s" if self.rate_per_s else "no rate limit"
        stop = f"stop: touch {self.kill_file}" if self.kill_file else "no kill file"
        return f"{self.environment}: {methods}, hosts {', '.join(sorted(self.allowed_hosts)) or 'any'}, {rate}, {stop}"


ACTIVE: RunSafety | None = None
"""The safety of this process's run, for paths that build their plugin later (the Manager's
a05 stage runner). One run per process, as `ecvt run` makes."""


def activate(safety: RunSafety | None) -> RunSafety | None:
    global ACTIVE  # one run per process
    ACTIVE = safety
    return safety


def audit(path: Path, event: str, **details: Any) -> None:
    """One line in the run's audit.jsonl (the hash chain comes with M8-T7, ADR 0046)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    line = {"ts": datetime.now(UTC).isoformat(timespec="seconds"), "event": event, **details}
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(line, sort_keys=True, ensure_ascii=False) + "\n")


LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})


def _with_loopback(hosts: set[str]) -> set[str]:
    """127.0.0.1, localhost and ::1 are one machine: naming one allows all three."""
    return hosts | LOOPBACK if hosts & LOOPBACK else hosts


def target_settings(target_dir: str | Path | None, environ: dict[str, str] | None = None) -> dict[str, Any]:
    """environment, hosts and rate limit of the target source(s) in `<target>/ecvt.yaml`."""
    from ecvt.sources import load

    if not target_dir:
        return {}
    path = Path(target_dir)
    path = path if path.name == "ecvt.yaml" else (path if path.is_dir() else path.parent) / "ecvt.yaml"
    if not path.is_file():
        return {}
    targets = load(path).of_type("target")
    if not targets:
        return {}
    environ = os.environ if environ is None else environ
    envs = {t.environment for t in targets}
    # Several targets: the strictest environment applies until runs name a target.
    strict = "prod" if "prod" in envs else ("staging" if "staging" in envs else "dev")
    urls = [t.base_url or environ.get(t.base_url_env or "", "") for t in targets]
    rates = [t.rate_limit_per_s for t in targets if t.rate_limit_per_s]
    contracts = [t.test_data for t in targets if t.test_data is not None]
    return {
        "test_data": contracts[0] if len(contracts) == 1 else None,
        "environment": strict,
        "target_hosts": sorted({host_of(u) for u in urls if u}),
        "allowed_hosts": sorted({h.lower() for t in targets for h in t.allowed_hosts}),
        "rate_per_s": min(rates) if rates else None,
    }


def build(*, base_url: str, target_dir: str | Path | None = None, environment: str | None = None,
          rate_per_s: float | None = None, kill_file: str | Path | None = None,
          allow_prod_writes: str | None = None, out_dir: str | Path | None = None,
          audit_path: Path | None = None) -> RunSafety:  # fmt: skip
    """The safety of one run: flags win over `ecvt.yaml`, which wins over the defaults."""
    from_yaml = target_settings(target_dir)
    env = environment or from_yaml.get("environment") or "dev"
    yaml_env = from_yaml.get("environment")
    if yaml_env == "prod" and env != "prod":
        raise RunRefused(f"the target is prod in ecvt.yaml; --environment {env} cannot loosen it")
    hosts = set(from_yaml.get("target_hosts", [])) | set(from_yaml.get("allowed_hosts", []))
    if from_yaml.get("target_hosts"):
        hosts = _with_loopback(hosts)
        if host_of(base_url) not in hosts:
            raise RunRefused(f"--base-url host {host_of(base_url) or '?'} is not the target's in ecvt.yaml "
                             f"(allowed: {', '.join(sorted(hosts))}); add it to the target's allowed_hosts")  # fmt: skip
    else:
        hosts = _with_loopback(hosts | {host_of(base_url)})
    rate = rate_per_s or from_yaml.get("rate_per_s") or DEFAULT_RATE[env]
    kill = kill_file or os.environ.get(KILL_ENV) or (Path(out_dir) / KILL_FILE if out_dir else None)
    safety = RunSafety(environment=env, base_url=base_url, allowed_hosts=frozenset(hosts),
                       rate_per_s=rate, kill_file=Path(kill) if kill else None,
                       prod_writes_reason=allow_prod_writes if env == "prod" else None)  # fmt: skip
    if safety.prod_writes_reason is not None:
        audit(audit_path or Path(out_dir or ".") / "audit.jsonl", "prod_write_override",
              reason=safety.prod_writes_reason, base_url=base_url, user=os.environ.get("USER", "?"))  # fmt: skip
    return safety
