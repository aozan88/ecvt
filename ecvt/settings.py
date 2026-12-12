"""Spend settings: what may cost the owner money, and how much a measurement runs
(ADR 0031).

ECVT is public. Anyone can open a page served by `ecvt serve` or run a script
against the owner's key, so nothing that calls a paid model starts unless a
setting allows it:

- `spend.page_runs` — `POST /runs` (the browser page, n8n) may start a run. Off:
  the server stays read-only (history, reports, change flows).
- `spend.measurement` — the measurement scripts (`scripts/change_benchmark.py`,
  `route_benchmark.py`, `baseline.py`, `n_run.py`, `measure_a03.py`, and the eval
  runner outside `--offline`) may make paid calls. Off: only their free parts run.

How many runs a measurement makes, and its ceiling, are settings too
(`measurement.*`): development counts now, live counts later, no code change.

Read in this order, later wins:
1. the defaults below, mirrored in `ecvt-settings.yaml` (committed);
2. `ecvt-settings.yaml` at the repository root;
3. `ecvt-settings.local.yaml` beside it (gitignored: one machine's choice);
4. `ECVT_ALLOW_PAGE_RUNS` / `ECVT_ALLOW_MEASUREMENT` (`1`/`true` or `0`/`false`).

The `ecvt` CLI itself is not gated: whoever runs it uses their own key.

Two settings are not about spend: `ownership.map`, the file `owner` / `department`
come from (ADR 0042), and `knowledge.path`, where a09's knowledge file lives; set, it
must be outside the repository (a private target's signatures, ADR 0051).
"""

from __future__ import annotations

import copy
import os
import sys
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
SETTINGS_FILE = "ecvt-settings.yaml"
LOCAL_FILE = "ecvt-settings.local.yaml"
ENV = {"page_runs": "ECVT_ALLOW_PAGE_RUNS", "measurement": "ECVT_ALLOW_MEASUREMENT"}

DEFAULTS: dict[str, Any] = {
    "spend": {"page_runs": False, "measurement": False},
    "measurement": {
        "max_usd": 20.0,
        "change": {"runs": 10, "opus_budget_usd": 1.0},
        "injection": {"ecvt_runs": 10, "opus_runs": 2},
    },
    "ownership": {"map": None},  # ADR 0042: path of the ownership map, relative to the repo root
    "knowledge": {"path": None},  # ADR 0051: a09's knowledge.json; set, it must be outside the repository
}


class SpendDisabled(RuntimeError):
    """A paid call was asked for while its setting is off."""


RETIRED = {"router"}  # ADR 0053: router.max_usd capped the removed open-case check; read, then ignored


def _merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in (over or {}).items():
        if key in RETIRED:
            continue
        if key not in base:
            raise ValueError(f"unknown setting {key!r}; known: {', '.join(sorted(base))}")
        out[key] = _merge(base[key], value) if isinstance(base[key], dict) else value
    return out


def _flag(text: str) -> bool:
    if text.strip().lower() in ("1", "true", "yes", "on"):
        return True
    if text.strip().lower() in ("0", "false", "no", "off", ""):
        return False
    raise ValueError(f"expected true or false, got {text!r}")


def load_settings(root: Path | None = None, environ: dict[str, str] | None = None) -> dict[str, Any]:
    root = root or REPO_ROOT
    environ = os.environ if environ is None else environ
    settings = copy.deepcopy(DEFAULTS)
    for name in (SETTINGS_FILE, LOCAL_FILE):
        path = root / name
        if path.is_file():
            try:
                settings = _merge(settings, yaml.safe_load(path.read_text(encoding="utf-8")) or {})
            except ValueError as exc:
                raise ValueError(f"{name}: {exc}") from exc
    for key, var in ENV.items():
        if var in environ:
            settings["spend"][key] = _flag(environ[var])
    return settings


def spend_allowed(kind: str, settings: dict[str, Any] | None = None) -> bool:
    if kind not in ENV:
        raise ValueError(f"unknown spend kind {kind!r}")
    return bool((settings or load_settings())["spend"][kind])


def require_spend(kind: str, what: str, settings: dict[str, Any] | None = None) -> None:
    """Refuse `what` unless `spend.<kind>` is on, saying how to turn it on."""
    if not spend_allowed(kind, settings):
        raise SpendDisabled(
            f"{what} makes paid model calls, and spend.{kind} is off. Turn it on in "
            f"{LOCAL_FILE} (spend: {{{kind}: true}}) or with {ENV[kind]}=1."
        )


def gate(kind: str, what: str) -> bool:
    """For a script's main: False, with the reason on stderr, when `what` may not spend."""
    try:
        require_spend(kind, what)
    except SpendDisabled as exc:
        print(f"Not run: {exc}", file=sys.stderr)
        return False
    return True


def ownership_map(settings: dict[str, Any] | None = None) -> Path | None:
    """The ownership map the settings name (ADR 0042), or None. A private target's map
    is named in `ecvt-settings.local.yaml`, so its path never enters the repository."""
    value = (settings or load_settings())["ownership"]["map"]
    if not value:
        return None
    path = Path(value) if Path(value).is_absolute() else REPO_ROOT / value
    if not path.is_file():
        raise ValueError(f"ownership.map: no file at {path}")
    return path


def knowledge_path(settings: dict[str, Any] | None = None) -> Path | None:
    """Where a09's knowledge file lives (ADR 0051), or None. Set, it must resolve
    outside the repository: it is there for a private target, whose signatures and
    flow names never enter the repository. Name it in `ecvt-settings.local.yaml`."""
    value = (settings or load_settings())["knowledge"]["path"]
    if not value:
        return None
    path = Path(value).expanduser()
    path = path if path.is_absolute() else REPO_ROOT / path
    if path.resolve().is_relative_to(REPO_ROOT.resolve()):
        raise ValueError(f"knowledge.path: {value} is inside the repository; a private target's knowledge "
                         "lives outside it (ADR 0051). Leave it empty to use runs/knowledge.json.")  # fmt: skip
    return path


def measurement(*keys: str, settings: dict[str, Any] | None = None) -> Any:
    """A value under `measurement`, e.g. `measurement("injection", "opus_runs")`."""
    value: Any = (settings or load_settings())["measurement"]
    for key in keys:
        value = value[key]
    return value
