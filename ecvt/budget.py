"""Spend caps per project: one run, one day (M8-T10).

`ecvt.yaml` sets them; `--max-usd` sets (or lowers) the run cap for one command:

    budget:
      run_max_usd: 0.50   # one command (a run, an impact, a PR comment)
      day_max_usd: 5.00   # every command of this project on one UTC day

What counts is what T7 counts: every model call in `audit.LEDGER` (`run.json`
`model_usage.cost_usd`), failed attempts included. A call starts only while both caps
still have room, so a run can pass its cap by at most the one call already under way.
Once a cap is reached the model is **off** for the rest of the command:
`structured_call` raises `BudgetExceeded`, a `StructuredCallError`, so every caller
that already survives a failed model call keeps going without it. The impact walk is
code: its answer stands (`impact.json` `model_error` says why), and so does every
deterministic check.

The day's spend is a ledger of one line per command, `{date, project, usd}`: amounts
only, no text (`runs/budget-ledger.jsonl`, or `budget.ledger` in `ecvt.yaml`).
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ecvt import audit

LEDGER_FILE = "budget-ledger.jsonl"


def today() -> str:
    return datetime.now(UTC).date().isoformat()


def day_spent(ledger: Path, project: str, day: str | None = None) -> float:
    """What `project` has spent on `day` (UTC, default today), from the ledger."""
    if not ledger.is_file():
        return 0.0
    day = day or today()
    total = 0.0
    for line in ledger.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get("date") == day and row.get("project") == project:
            total += float(row.get("usd") or 0)
    return round(total, 6)


@dataclass
class Budget:
    project: str = ""
    run_max_usd: float | None = None
    day_max_usd: float | None = None
    ledger: Path | None = None
    day_before: float = 0.0  # the project's spend today before this command
    start: float = 0.0  # audit.LEDGER's total when the command began
    off: str | None = None  # why the model is off, once it is
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @property
    def spent(self) -> float:
        """This command's model spend so far."""
        return round(audit.LEDGER.total_usd() - self.start, 6)

    @property
    def capped(self) -> bool:
        return self.run_max_usd is not None or self.day_max_usd is not None

    def check(self, label: str) -> None:
        """Before a model call: raise `BudgetExceeded` once a cap is reached."""
        with self._lock:
            if self.off is None:
                spent = self.spent
                if self.run_max_usd is not None and spent >= self.run_max_usd:
                    self.off = f"run spend ${spent:.4f} reached run_max_usd ${self.run_max_usd:.2f}"
                elif self.day_max_usd is not None and self.day_before + spent >= self.day_max_usd:
                    self.off = (f"{self.project or 'project'} spend today ${self.day_before + spent:.4f} "
                                f"reached day_max_usd ${self.day_max_usd:.2f}")  # fmt: skip
                if self.off and audit.ACTIVE is not None:
                    audit.ACTIVE.append("budget", reason=self.off, spent_usd=spent, **self.limits())
            if self.off is not None:
                from ecvt.llm import BudgetExceeded, Usage

                raise BudgetExceeded(f"{label}: model off, {self.off}; nothing was sent", attempts=[self.off],
                                     usage=Usage(model=""))  # fmt: skip

    def remaining(self) -> float | None:
        """Room left under the tighter cap (for the a01 SDK session's own cap)."""
        room = [c - s for c, s in ((self.run_max_usd, self.spent),
                                   (self.day_max_usd, self.day_before + self.spent)) if c is not None]  # fmt: skip
        return max(0.0, round(min(room), 6)) if room else None

    def limits(self) -> dict[str, Any]:
        return {"run_max_usd": self.run_max_usd, "day_max_usd": self.day_max_usd}

    def summary(self) -> dict[str, Any]:
        """`run.json` `budget`."""
        return {**self.limits(), "spent_usd": self.spent, "day_spent_usd": round(self.day_before + self.spent, 6),
                "model_off": self.off}  # fmt: skip

    def settle(self) -> None:
        """After the command: add its spend to the day ledger."""
        if self.ledger is None or not self.project or self.spent <= 0:
            return
        self.ledger.parent.mkdir(parents=True, exist_ok=True)
        with self.ledger.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"date": today(), "project": self.project, "usd": self.spent}) + "\n")


_BUDGET: contextvars.ContextVar[Budget | None] = contextvars.ContextVar("ecvt_budget", default=None)


def current() -> Budget | None:
    return _BUDGET.get()


def check(label: str) -> None:
    budget = current()
    if budget is not None and budget.capped:
        budget.check(label)


@contextlib.contextmanager
def session(*, project: str = "", run_max_usd: float | None = None, day_max_usd: float | None = None,
            ledger: str | Path | None = None) -> Iterator[Budget]:  # fmt: skip
    """The caps of one command; its spend is added to the day ledger when it ends."""
    for name, value in (("run_max_usd", run_max_usd), ("day_max_usd", day_max_usd)):
        if value is not None and value < 0:
            raise ValueError(f"budget: {name} must be >= 0")
    path = Path(ledger) if ledger else None
    budget = Budget(project=project, run_max_usd=run_max_usd, day_max_usd=day_max_usd, ledger=path,
                    day_before=day_spent(path, project) if path and day_max_usd is not None else 0.0,
                    start=audit.LEDGER.total_usd())  # fmt: skip
    token = _BUDGET.set(budget)
    try:
        yield budget
    finally:
        _BUDGET.reset(token)
        budget.settle()


__all__ = ["LEDGER_FILE", "Budget", "check", "current", "day_spent", "session", "today"]
