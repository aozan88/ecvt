"""Egress: what leaves for the model provider, and what never does (M8-T3, ADR 0045).

Every model request in ECVT goes through `ecvt.llm.structured_call`, which asks this
module first (`prepare_request`). That one choke point gives three guarantees:

- **`--no-model` means zero provider traffic.** A command run without the model opens an
  egress session with `allow_model=False`; any request then raises `EgressBlocked` before
  a client exists, so no socket opens (tested at the socket level).
- **`send_to_model` is enforced.** The session carries the strictest setting of the
  sources the command reads (`ecvt.yaml`): `false` blocks the request, `redacted` redacts
  personal data and credentials from the system and user text first, `true` sends as is.
- **Every request is logged** to `egress.jsonl` beside the command's output: call, model,
  attempt, bytes, sha256 of the exact payload, source ids, policy and redaction counts.
  Never the text.

Redaction covers credentials (tokens, keys, passwords, auth headers, secrets in URLs)
and personal data under KVKK / GDPR: e-mail, Turkish mobile numbers, T.C. kimlik no
(checksum), IBAN (mod 97), payment card numbers (Luhn), IPv4 addresses.

`mask()` / `mask_text()` remove credentials (not personal data) from what ECVT writes:
`executions.jsonl`, reports (`.md`, `.html`, `impact-report.json`), the audit (M8-T7).
"""

from __future__ import annotations

import contextlib
import contextvars
import hashlib
import json
import os
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ecvt.sources import SECRET_PATTERNS

LOG_FILE = "egress.jsonl"
NO_MODEL_ENV = "ECVT_NO_MODEL"  # a subprocess inherits the guarantee
POLICY_ORDER = {"false": 0, "redacted": 1, "true": 2}


class EgressBlocked(PermissionError):
    """A model request was refused before it was made. Nothing left the machine."""


# --- redaction


def _tckn_ok(digits: str) -> bool:
    d = [int(c) for c in digits]
    if len(d) != 11 or d[0] == 0:
        return False
    tenth = ((d[0] + d[2] + d[4] + d[6] + d[8]) * 7 - (d[1] + d[3] + d[5] + d[7])) % 10
    return tenth == d[9] and sum(d[:10]) % 10 == d[10]


def _iban_ok(value: str) -> bool:
    raw = value.replace(" ", "").upper()
    if not 15 <= len(raw) <= 34:
        return False
    moved = raw[4:] + raw[:4]
    number = "".join(str(int(c, 36)) for c in moved)
    return int(number) % 97 == 1


def _luhn_ok(value: str) -> bool:
    digits = [int(c) for c in value if c.isdigit()]
    if not 13 <= len(digits) <= 19 or len(set(digits)) == 1:
        return False
    total = 0
    for i, n in enumerate(reversed(digits)):
        if i % 2:
            n = n * 2 - 9 if n * 2 > 9 else n * 2
        total += n
    return total % 10 == 0


def _ip_ok(value: str) -> bool:
    parts = value.split(".")
    return all(p.isdigit() and int(p) <= 255 for p in parts) and value not in ("127.0.0.1", "0.0.0.0")


# (kind, pattern, check on the match). Order matters: credentials first, then the
# longest personal-data shapes, so a card number is not half-eaten by a phone pattern.
CREDENTIAL_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("credential", re.compile(
        r"(?i)\b(authorization|proxy-authorization|x-api-key|api[_-]?key|access[_-]?token|"
        r"refresh[_-]?token|client[_-]?secret|password|passwd|secret|token)(\"?\s*[:=]\s*\"?)"
        r"(?:(?:bearer|basic|token)\s+)?[^\s\"',;&}]{4,}")),
    ("credential", re.compile(r"(?i)([?&](?:api_?key|key|token|access_token|password|secret|sig|signature)=)[^&\s\"']+")),
    ("credential", re.compile(r"(?i)(://[^/\s:@]+:)[^@\s/]+(@)")),
]  # fmt: skip
PERSONAL_RULES: list[tuple[str, re.Pattern[str], Any]] = [
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), None),
    ("iban", re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,4})?\b"), _iban_ok),
    ("card", re.compile(r"\b\d(?:[ -]?\d){12,18}\b"), _luhn_ok),
    ("tckn", re.compile(r"\b[1-9]\d{10}\b"), _tckn_ok),
    ("phone", re.compile(r"(?<![\d.])(?:\+90[ -]?|0)?5\d{2}[ -]?\d{3}[ -]?\d{2}[ -]?\d{2}(?![\d.])"), None),
    ("ipv4", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), _ip_ok),
]


def _mask_credentials(text: str, counts: Counter[str]) -> str:
    def keep_key(match: re.Match[str]) -> str:
        if "[REDACTED" in match.group(0):  # an earlier rule took it already
            return match.group(0)
        counts["credential"] += 1
        groups = [g for g in match.groups() if g is not None]
        if len(groups) == 2 and groups[1] == "@":  # user:password@ in a URL
            return f"{groups[0]}[REDACTED]@"
        return "".join(groups) + "[REDACTED]"

    for _kind, pattern in CREDENTIAL_RULES:
        text = pattern.sub(keep_key, text)
    for what, pattern in SECRET_PATTERNS:
        if what == "a password in a URL":
            continue  # handled above, keeping the user and host
        text, n = pattern.subn("[REDACTED:credential]", text)
        counts["credential"] += n
    return text


def redact(text: str) -> tuple[str, dict[str, int]]:
    """Credentials and personal data out of a text bound for a model. Returns the text
    and the count per kind."""
    counts: Counter[str] = Counter()
    text = _mask_credentials(text, counts)
    for kind, pattern, check in PERSONAL_RULES:

        def sub(match: re.Match[str], kind: str = kind, check: Any = check) -> str:
            if check is not None and not check(match.group(0)):
                return match.group(0)
            counts[kind] += 1
            return f"[REDACTED:{kind}]"

        text = pattern.sub(sub, text)
    return text, {k: v for k, v in counts.items() if v}


def mask_text(text: str) -> str:
    """Credentials only (auth headers, tokens, keys, URL secrets): for what ECVT writes."""
    return _mask_credentials(text, Counter())


SENSITIVE_KEY = re.compile(
    r"(?i)^(authorization|proxy-authorization|cookie|set-cookie|x-api-key|api[_-]?key|.*token|.*secret|"
    r"password|passwd|client[_-]?secret|x-auth-.*)$"
)


def mask(value: Any) -> Any:
    """A JSON-like value with credential-named keys blanked and credentials in strings masked."""
    if isinstance(value, dict):
        return {k: ("[REDACTED]" if isinstance(v, str) and v and SENSITIVE_KEY.match(str(k)) else mask(v))
                for k, v in value.items()}  # fmt: skip
    if isinstance(value, list):
        return [mask(v) for v in value]
    if isinstance(value, str):
        return mask_text(value)
    return value


# --- the session


@dataclass
class Session:
    allow_model: bool = True
    policy: str = "true"  # the strictest send_to_model of the sources the command reads
    sources: list[str] = field(default_factory=list)
    log_path: Path | None = None
    requests: int = 0


_SESSION: contextvars.ContextVar[Session | None] = contextvars.ContextVar("ecvt_egress", default=None)


def current() -> Session:
    session = _SESSION.get()
    if session is None:
        session = Session(allow_model=os.environ.get(NO_MODEL_ENV, "") not in ("1", "true", "yes"))
    return session


@contextlib.contextmanager
def session(*, allow_model: bool = True, policy: str = "true", sources: list[str] | None = None,
            log_path: str | Path | None = None) -> Iterator[Session]:  # fmt: skip
    """The egress rules for one command. Nested sessions can only tighten."""
    outer = current()
    if policy not in POLICY_ORDER:
        raise ValueError(f"unknown send_to_model policy {policy!r}")
    inner = Session(
        allow_model=allow_model and outer.allow_model,
        policy=min(policy, outer.policy, key=POLICY_ORDER.__getitem__),
        sources=sorted(set(outer.sources) | set(sources or [])),
        log_path=Path(log_path) if log_path else outer.log_path,
    )
    token = _SESSION.set(inner)
    previous_env = os.environ.get(NO_MODEL_ENV)
    if not inner.allow_model:
        os.environ[NO_MODEL_ENV] = "1"  # subprocesses (e.g. the a01 agent loop) inherit it
    try:
        yield inner
    finally:
        _SESSION.reset(token)
        if not inner.allow_model:
            if previous_env is None:
                os.environ.pop(NO_MODEL_ENV, None)
            else:
                os.environ[NO_MODEL_ENV] = previous_env


def policy_of(project: Any, kinds: tuple[str, ...] = ("repo", "docs", "db", "integration")) -> tuple[str, list[str]]:
    """The strictest `send_to_model` among a project's content sources, and their ids."""
    chosen = [s for s in project.sources if s.type in kinds]
    if not chosen:
        return "true", []
    strictest = min((str(s.send_to_model) for s in chosen), key=POLICY_ORDER.__getitem__)
    return strictest, [s.id for s in chosen]


def check_allowed(label: str) -> Session:
    """Raise before any client is built when this request may not leave."""
    s = current()
    if not s.allow_model:
        raise EgressBlocked(f"{label}: no model in this run (--no-model); nothing was sent")
    if s.policy == "false":
        raise EgressBlocked(f"{label}: source(s) {', '.join(s.sources) or '?'} are send_to_model: false; "
                            "run with --no-model, or open them in ecvt.yaml")  # fmt: skip
    return s


def prepare_request(label: str, system: list[str], user: str) -> tuple[list[str], str, dict[str, int]]:
    """Check the session and apply its policy to the texts of one structured call."""
    s = check_allowed(label)
    if s.policy != "redacted":
        return system, user, {}
    total: Counter[str] = Counter()
    out = []
    for text in system:
        clean, counts = redact(text)
        total.update(counts)
        out.append(clean)
    user, counts = redact(user)
    total.update(counts)
    return out, user, {k: v for k, v in total.items() if v}


def record(label: str, model: str, attempt: int, payload: dict[str, Any], redactions: dict[str, int]) -> None:
    """One line per request actually sent: sizes and hashes, never the text."""
    s = current()
    s.requests += 1
    if s.log_path is None:
        return
    body = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode()
    line = {
        "ts": datetime.now(UTC).isoformat(timespec="seconds"),
        "call": label,
        "model": model,
        "attempt": attempt,
        "bytes": len(body),
        "sha256": hashlib.sha256(body).hexdigest(),
        "sources": s.sources,
        "policy": s.policy,
        "redactions": redactions,
        "redaction_count": sum(redactions.values()),
    }
    s.log_path.parent.mkdir(parents=True, exist_ok=True)
    with s.log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(line, sort_keys=True) + "\n")
