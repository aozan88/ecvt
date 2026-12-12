"""Append-only, hash-chained audit log of a run (M8-T7, ADR 0046).

Every `ecvt run` writes `audit.jsonl` beside its outputs: one JSON line per event,
written by code only and never rewritten. Each line carries `ts`, `run_id`, `seq`,
`prev` (the previous line's hash, or 64 zeros) and its own `hash`, so an edited,
removed or reordered line breaks the chain and `verify` says where.

Events: `trigger` (who or what started the run, the `ecvt.yaml` hash), `source` (id
and content hash of what was read), `egress` (a pointer to the `egress.jsonl` line),
`decision` (decision, evidence pointer, source label), `output` (hash of each
artifact), `cost` (one per model call), `prune` (retention removed whole files),
`prod_write_override` (M8-T4) and `end`.

No content: hashes, ids and pointers only. Values go through `egress.mask`, and a
string longer than `MAX_TEXT` is stored as its hash and length, never as text.

`LEDGER` counts every model call of the process (failed attempts and abandoned
stage threads included), per model; `run.json` gets its `model_usage` from it and
the M8-T10 budget cap reads its total.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from ecvt import egress

AUDIT_FILE = "audit.jsonl"
GENESIS = "0" * 64
MAX_TEXT = 256
EVENTS = frozenset({
    "trigger", "source", "egress", "decision", "output", "cost", "prune",
    "prod_write_override", "settings", "budget", "end",
})  # fmt: skip
LABELS = frozenset({"walk", "model", "rule", "hint", "human"})
TRIGGERS = frozenset({"cli", "pr", "ci", "watcher", "page"})
TRIGGER_ENV = "ECVT_TRIGGER"
CSV_COLUMNS = ("file", "run_id", "seq", "ts", "event", "fields", "prev", "hash")


class AuditBroken(ValueError):
    """The chain of an audit file does not hold."""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _canonical(line: dict[str, Any]) -> bytes:
    return json.dumps(line, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def line_hash(line: dict[str, Any]) -> str:
    """sha256 of the line without its own `hash`."""
    return hashlib.sha256(_canonical({k: v for k, v in line.items() if k != "hash"})).hexdigest()


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def no_content(value: Any) -> Any:
    """Credentials masked; a long text becomes its hash and length (pointer, not content)."""
    value = egress.mask(value)
    if isinstance(value, str) and len(value) > MAX_TEXT:
        return {"sha256": hashlib.sha256(value.encode()).hexdigest(), "chars": len(value)}
    if isinstance(value, dict):
        return {str(k): no_content(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [no_content(v) for v in value]
    return value


def _last_line(path: Path) -> str | None:
    if not path.is_file():
        return None
    lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    return lines[-1] if lines else None


class AuditLog:
    """One audit file. Opening an existing file continues its chain; lines are only appended."""

    def __init__(self, path: Path, run_id: str) -> None:
        self.path = Path(path)
        self.run_id = run_id
        self._lock = threading.Lock()
        last = _last_line(self.path)
        try:
            data = json.loads(last) if last else None
            self._seq, self._prev = (int(data["seq"]) + 1, str(data["hash"])) if data else (0, GENESIS)
        except (ValueError, KeyError, TypeError):  # a damaged tail: the chain shows it
            self._seq, self._prev = -1, hashlib.sha256((last or "").encode()).hexdigest()

    def append(self, event: str, **fields: Any) -> dict[str, Any]:
        if event not in EVENTS:
            raise ValueError(f"unknown audit event {event!r}")
        if event == "decision" and fields.get("label") not in LABELS:
            raise ValueError(f"decision label must be one of {sorted(LABELS)}")
        with self._lock:
            line = {**no_content(fields), "ts": _now(), "run_id": self.run_id, "seq": self._seq,
                    "event": event, "prev": self._prev}  # fmt: skip
            line["hash"] = line_hash(line)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(line, sort_keys=True, ensure_ascii=False) + "\n")
            self._seq += 1
            self._prev = line["hash"]
        return line


@dataclass
class Verdict:
    ok: bool
    lines: int
    line_no: int | None = None
    reason: str = ""

    def describe(self, path: Path | str) -> str:
        if self.ok:
            return f"{path}: chain intact ({self.lines} lines)"
        return f"{path}: chain broken at line {self.line_no}: {self.reason}"


def verify(path: Path) -> Verdict:
    """Check every line: its own hash, the previous line's hash and the sequence."""
    prev, seq, count = GENESIS, 0, 0
    for no, raw in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not raw.strip():
            continue
        count += 1
        try:
            line = json.loads(raw)
        except json.JSONDecodeError:
            return Verdict(False, count, no, "not JSON")
        missing = [k for k in ("ts", "run_id", "seq", "event", "prev", "hash") if k not in line]
        if missing:
            return Verdict(False, count, no, f"missing {', '.join(missing)}")
        if line["hash"] != line_hash(line):
            return Verdict(False, count, no, "line changed after it was written")
        if line["prev"] != prev:
            return Verdict(False, count, no, "previous line removed, changed or reordered")
        if line["seq"] != seq:
            return Verdict(False, count, no, f"seq {line['seq']}, expected {seq}")
        prev, seq = line["hash"], seq + 1
    return Verdict(True, count)


def read(path: Path) -> list[dict[str, Any]]:
    return [json.loads(ln) for ln in Path(path).read_text(encoding="utf-8").splitlines() if ln.strip()]


def find(root: Path) -> list[Path]:
    root = Path(root)
    if root.is_file():
        return [root]
    if (root / AUDIT_FILE).is_file() and not root.joinpath("runs").is_dir():
        return [root / AUDIT_FILE]
    return sorted(root.rglob(AUDIT_FILE))


# --- show / export ----------------------------------------------------------

_HEAD = ("ts", "run_id", "seq", "event", "prev", "hash")


def _brief(line: dict[str, Any], width: int = 110) -> str:
    rest = {k: v for k, v in line.items() if k not in _HEAD}
    text = " ".join(f"{k}={json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v}"
                    for k, v in sorted(rest.items()))  # fmt: skip
    return text if len(text) <= width else text[: width - 1] + "…"


def show(path: Path) -> list[str]:
    """`ecvt audit show`: the chain's state, then one row per event."""
    verdict = verify(path)
    rows = [verdict.describe(path)]
    for line in read(path) if verdict.ok else []:
        rows.append(f"{line['seq']:>4}  {line['ts']}  {line['event']:<20} {_brief(line)}")
    return rows


def _since(value: str | None) -> datetime | None:
    if not value:
        return None
    when = datetime.fromisoformat(value)
    return when if when.tzinfo else when.replace(tzinfo=UTC)


def export(root: Path, since: str | None = None, fmt: str = "jsonl") -> str:
    """Every audit line under `root`, after each file's chain is verified."""
    files = find(root)
    for path in files:
        if not (verdict := verify(path)).ok:
            raise AuditBroken(verdict.describe(path))
    cutoff = _since(since)
    rows = [
        (path, line) for path in files for line in read(path)
        if cutoff is None or datetime.fromisoformat(line["ts"]) >= cutoff
    ]  # fmt: skip
    if fmt == "jsonl":
        return "".join(json.dumps({"file": _rel(p, root), **ln}, sort_keys=True, ensure_ascii=False) + "\n"
                       for p, ln in rows)  # fmt: skip
    if fmt != "csv":
        raise ValueError(f"unknown format {fmt!r}")
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    for path, ln in rows:
        fields = {k: v for k, v in ln.items() if k not in _HEAD}
        writer.writerow([_rel(path, root), ln["run_id"], ln["seq"], ln["ts"], ln["event"],
                         json.dumps(fields, sort_keys=True, ensure_ascii=False), ln["prev"], ln["hash"]])  # fmt: skip
    return out.getvalue()


def _rel(path: Path, root: Path) -> str:
    base = Path(root) if Path(root).is_dir() else Path(root).parent
    try:
        return Path(os.path.relpath(path, base)).as_posix()
    except ValueError:
        return Path(path).as_posix()


# --- retention --------------------------------------------------------------


def _last_ts(path: Path) -> datetime:
    try:
        return datetime.fromisoformat(json.loads(_last_line(path) or "")["ts"])
    except (ValueError, KeyError, TypeError):
        return datetime.fromtimestamp(path.stat().st_mtime, UTC)


def prune(root: Path, retention_days: int, log: AuditLog | None = None,
          now: datetime | None = None) -> list[Path]:  # fmt: skip
    """Remove whole audit files whose last event is older than the retention; the removal
    is itself an event in `log` (the current run's audit)."""
    cutoff = (now or datetime.now(UTC)) - timedelta(days=retention_days)
    keep = log.path.resolve() if log else None
    removed: list[dict[str, Any]] = []
    gone: list[Path] = []
    for path in find(root):
        if path.resolve() == keep or _last_ts(path) >= cutoff:
            continue
        run_ids = sorted({ln.get("run_id", "?") for ln in _safe_read(path)})
        removed.append({"file": _rel(path, root), "sha256": file_sha256(path), "run_ids": run_ids,
                        "last_ts": _last_ts(path).isoformat(timespec="seconds")})  # fmt: skip
        path.unlink()
        gone.append(path)
    if removed and log is not None:
        log.append("prune", retention_days=retention_days, removed=removed)
    return gone


def _safe_read(path: Path) -> list[dict[str, Any]]:
    out = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(raw))
        except json.JSONDecodeError:
            continue
    return out


# --- cost ledger -------------------------------------------------------------

_USAGE_KEYS = ("calls", "input_tokens", "output_tokens", "cache_read_tokens",
               "cache_write_tokens", "total_tokens")  # fmt: skip


@dataclass
class CostLedger:
    """Every model call of this process, from `llm.structured_call` (one run per process)."""

    calls: list[dict[str, Any]] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def add(self, label: str, model: str, attempt: int, usage: dict[str, Any]) -> None:
        row = {"call": label, "model": model, "attempt": attempt,
               **{k: usage.get(k) for k in (*_USAGE_KEYS[1:], "cost_usd")}}  # fmt: skip
        with self._lock:
            self.calls.append(row)

    def reset(self) -> None:
        with self._lock:
            self.calls = []

    def by_model(self) -> dict[str, dict[str, Any]]:
        return _sum_rows((c["model"], {**c, "calls": 1}) for c in list(self.calls))

    def total_usd(self) -> float:
        return round(sum(float(c.get("cost_usd") or 0) for c in list(self.calls)), 6)


def _sum_rows(rows: Iterable[tuple[str, dict[str, Any]]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for model, row in rows:
        acc = out.setdefault(model, {k: 0 for k in _USAGE_KEYS} | {"cost_usd": 0.0, "unpriced_calls": 0})
        for k in _USAGE_KEYS:
            acc[k] += int(row.get(k) or 0)
        if row.get("cost_usd") is None:
            acc["unpriced_calls"] += int(row.get("calls") or 1)
        else:
            acc["cost_usd"] = round(acc["cost_usd"] + float(row["cost_usd"]), 6)
    return out


LEDGER = CostLedger()

def model_usage(session: dict[str, Any] | None = None) -> dict[str, Any]:
    """`run.json` `model_usage`: the process's model calls per model, and in agent mode the
    Manager's own SDK session per model (Sonnet Manager and Haiku relays apart). The
    planner's single call already went through `structured_call`, so it is not counted twice."""
    calls = LEDGER.by_model()
    sdk: dict[str, dict[str, Any]] = {}
    if session and session.get("mode", "agent") == "agent":
        sdk = _sum_rows((m, {"calls": None, **r, "total_tokens": _sdk_tokens(r)})
                        for m, r in (session.get("model_usage") or {}).items())  # fmt: skip
    merged = _sum_rows([*((m, r) for m, r in calls.items()), *((m, r) for m, r in sdk.items())])
    for m, r in merged.items():  # sums of sums: unpriced counts add up as they are
        r["unpriced_calls"] = calls.get(m, {}).get("unpriced_calls", 0) + sdk.get(m, {}).get("unpriced_calls", 0)
    return {
        "cost_usd": round(sum(r["cost_usd"] for r in merged.values()), 6),
        "by_model": merged,
        "model_calls": calls,
        "manager_session": sdk,
    }


def _sdk_tokens(row: dict[str, Any]) -> int:
    if row.get("total_tokens") is not None:
        return int(row["total_tokens"])
    return sum(int(row.get(k) or 0) for k in ("input_tokens", "output_tokens",
                                              "cache_read_input_tokens", "cache_creation_input_tokens"))  # fmt: skip


# --- one run ----------------------------------------------------------------

ACTIVE: AuditLog | None = None


def activate(log: AuditLog | None) -> AuditLog | None:
    global ACTIVE  # one run per process, like run_safety.ACTIVE
    ACTIVE = log
    return log


def new_run_id() -> str:
    import uuid

    return f"run-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:6]}"


def trigger_of(environ: dict[str, str] | None = None, status_file: str | None = None) -> str:
    env = os.environ if environ is None else environ
    if env.get(TRIGGER_ENV) in TRIGGERS:
        return env[TRIGGER_ENV]
    if env.get("GITHUB_ACTIONS") == "true":
        return "pr" if env.get("GITHUB_EVENT_NAME", "").startswith("pull_request") else "ci"
    return "page" if status_file else "cli"


def _actor(env: dict[str, str]) -> str:
    return env.get("GITHUB_ACTOR") or env.get("USER") or env.get("USERNAME") or "?"


def _egress_lines() -> int:
    path = egress.current().log_path
    if path is None or not Path(path).is_file():
        return 0
    return sum(1 for _ in Path(path).open(encoding="utf-8"))


@dataclass
class RunAudit:
    """The audit of one `ecvt run`: opened before anything is sent, closed after outputs."""

    log: AuditLog
    run_dir: Path
    started: float
    egress_from: int

    @classmethod
    def open(cls, run_dir: Path, run_id: str, *, via: str, target: str | None, plugin: str | None,
             environment: str | None = None, status_file: str | None = None,
             environ: dict[str, str] | None = None) -> RunAudit:  # fmt: skip
        import time

        env = os.environ if environ is None else environ
        LEDGER.reset()
        log = AuditLog(Path(run_dir) / AUDIT_FILE, run_id)
        audit = cls(log=log, run_dir=Path(run_dir), started=time.time(), egress_from=_egress_lines())
        yaml = _ecvt_yaml(target)
        log.append("trigger", by=trigger_of(env, status_file), actor=_actor(env), command="run", via=via,
                   target=target, plugin=plugin, environment=environment,
                   ecvt_yaml_sha256=file_sha256(yaml) if yaml else None)  # fmt: skip
        if yaml:
            audit.source("ecvt.yaml", yaml)
        activate(log)
        return audit

    def source(self, source_id: str, path: Path | str) -> None:
        path = Path(path)
        if path.is_file():
            self.log.append("source", id=source_id, path=_shown(path),
                            sha256=file_sha256(path), bytes=path.stat().st_size)  # fmt: skip

    def egress(self) -> int:
        """One `egress` event per request sent in this run: a pointer into egress.jsonl."""
        path = egress.current().log_path
        if path is None or not Path(path).is_file():
            return 0
        ref = _rel(Path(path), self.run_dir)
        lines = Path(path).read_text(encoding="utf-8").splitlines()
        for no, raw in enumerate(lines[self.egress_from:], self.egress_from + 1):
            try:
                rec = json.loads(raw)
            except json.JSONDecodeError:
                continue
            self.log.append("egress", ref=f"{ref}#L{no}", call=rec.get("call"), model=rec.get("model"),
                            attempt=rec.get("attempt"), bytes=rec.get("bytes"), sha256=rec.get("sha256"),
                            redaction_count=rec.get("redaction_count"))  # fmt: skip
        return max(0, len(lines) - self.egress_from)

    def decisions(self, scores: Path) -> int:
        """One `decision` per scored scenario: verdict, evidence pointer, rule or model."""
        if not scores.is_file():
            return 0
        n = 0
        for no, raw in enumerate(scores.read_text(encoding="utf-8").splitlines(), 1):
            if not raw.strip():
                continue
            s = json.loads(raw)
            judge = next((d for d in s.get("dimensions", []) if d.get("dimension") == "judge"), None)
            self.log.append("decision", subject=s.get("scenario_id"), decision=s.get("verdict"),
                            defect_suspected=s.get("defect_suspected"), label="model" if judge else "rule",
                            model=(judge or {}).get("model"), evidence=f"{_rel(scores, self.run_dir)}#L{no}")  # fmt: skip
            n += 1
        return n

    def costs(self, session: dict[str, Any] | None = None) -> None:
        """One `cost` per model call (abandoned threads and failed attempts included), plus
        the Manager's SDK session per model in agent mode."""
        for c in list(LEDGER.calls):
            self.log.append("cost", source="model_call", **c)
        if session and session.get("mode", "agent") == "agent":
            for model, row in (session.get("model_usage") or {}).items():
                self.log.append("cost", source="manager_session", model=model, **row)

    def outputs(self, skip: Iterable[str] = ()) -> int:
        """One `output` per file written under the run directory during this run."""
        skip_names = {AUDIT_FILE, egress.LOG_FILE, *skip}
        n = 0
        for path in sorted(p for p in self.run_dir.rglob("*") if p.is_file()):
            rel = path.relative_to(self.run_dir)
            if path.name in skip_names or rel.parts[0] == "runs" or path.suffix == ".tmp":
                continue
            if path.stat().st_mtime + 1 < self.started:
                continue
            self.log.append("output", path=rel.as_posix(), sha256=file_sha256(path), bytes=path.stat().st_size)
            n += 1
        return n

    def close(self, status: str, exit_code: int, session: dict[str, Any] | None = None,
              skip: Iterable[str] = ()) -> None:  # fmt: skip
        self.egress()
        self.costs(session)
        self.outputs(skip)
        self.log.append("end", status=status, exit_code=exit_code, cost_usd=model_usage(session)["cost_usd"])
        activate(None)


def _shown(path: Path) -> str:
    """Relative to the working folder when inside it, else as given."""
    try:
        return path.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _ecvt_yaml(target: str | None) -> Path | None:
    if not target:
        return None
    path = Path(target)
    path = path if path.name == "ecvt.yaml" else (path if path.is_dir() else path.parent) / "ecvt.yaml"
    return path if path.is_file() else None


def retention_days(target: str | None) -> int | None:
    """`audit.retention_days` of the target's ecvt.yaml, or None (keep everything)."""
    from ecvt.sources import load

    yaml = _ecvt_yaml(target)
    if yaml is None:
        return None
    settings = load(yaml).config.audit
    return settings.retention_days if settings else None
