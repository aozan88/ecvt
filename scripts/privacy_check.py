"""Leak check for gate G6 (ADR 0032): no personal data, no institution's data and no
institution's code in the repository, its published reports or the Domain Map.

It reads every file git tracks (`landing/` holds the published run reports and the
Domain Map's data) and, with `--path`, any other folder (a run's reports, change
flows). Rules, each a pattern a reader can check by hand:

  email          an address outside the documentation domains (gates/privacy.yaml)
  tckn           an 11-digit number with a valid Turkish ID checksum
  iban           a TR IBAN with a valid mod-97 check
  phone          a Turkish mobile number
  card           a 16-digit card number in groups of four with a valid Luhn check
  private_ip     an address in 10/8, 172.16/12 or 192.168/16
  internal_host  a host under .local / .internal / .corp / .lan / .intranet
  marking        a classification marking (confidential, proprietary, hizmete özel …)
  copyright      a "Copyright (c)" line: code someone else owns
  private_term   a term from ECVT_PRIVATE_TERMS (institution, people, hosts)
  private_plugin an institution plugin that grew past its registered stub

Private terms are never written in the repository: they come from the environment
(`.env` locally, a repository secret in CI), separated by newlines or commas. A
finding names the term by its number, never by its text, so a CI log does not
publish it.

    python scripts/privacy_check.py                 # exit 1 on any finding
    python scripts/privacy_check.py --path runs/    # also a folder outside git
"""

from __future__ import annotations

import argparse
import fnmatch
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "gates" / "privacy.yaml"
TERMS_ENV = "ECVT_PRIVATE_TERMS"
MAX_BYTES = 5_000_000  # larger files are data dumps, not something written by hand

_B, _E = r"(?<![\w.@-])", r"(?![\w@-]|\.\w)"  # a whole token, not part of a hash or id
PATTERNS = {
    "email": re.compile(
        r"(?<![\w.+-])[\w.%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})\b"
    ),
    "tckn": re.compile(_B + r"[1-9]\d{10}" + _E),
    "iban": re.compile(r"\bTR\d{2}(?: ?\d{4}){5} ?\d{2}\b"),
    "phone": re.compile(_B + r"(?:\+90|0)[ (]?5\d{2}\)?[ -]?\d{3}[ -]?\d{2}[ -]?\d{2}" + _E),
    "card": re.compile(_B + r"[3-6]\d{3}(?:[ -]\d{4}){3}" + _E),
    "private_ip": re.compile(
        _B + r"(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}" + _E
    ),
    "internal_host": re.compile(
        r"\b(?:[a-z0-9-]+\.)+(?:local|internal|corp|lan|intranet)\b", re.IGNORECASE
    ),
    "marking": re.compile(
        r"\b(?:confidential|proprietary|internal use only|trade secret|hizmete özel|"
        r"kuruma özel|ticari sır|gizlidir|kişiye özel)\b",
        re.IGNORECASE,
    ),
    "copyright": re.compile(r"\bcopyright\s*(?:\(c\)|©)", re.IGNORECASE),
}
_FILE_NAME = re.compile(
    r"^[.*]|\.local\.(?:ya?ml|json)\b", re.IGNORECASE
)  # `.env.local`, `x.local.yaml`: files, not hosts


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    rule: str
    detail: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.rule}: {self.detail}"


def tckn_valid(n: str) -> bool:
    d = [int(c) for c in n]
    return (
        len(d) == 11 and d[0] != 0
        and (sum(d[0:9:2]) * 7 - sum(d[1:8:2])) % 10 == d[9]
        and sum(d[:10]) % 10 == d[10]
    )  # fmt: skip


def iban_valid(s: str) -> bool:
    s = s.replace(" ", "")
    moved = s[4:] + s[:4]
    return int("".join(str(int(c, 36)) for c in moved)) % 97 == 1


def luhn_valid(s: str) -> bool:
    d = [int(c) for c in re.sub(r"\D", "", s)][::-1]
    return (
        sum(x if i % 2 == 0 else (x * 2 - 9 if x > 4 else x * 2) for i, x in enumerate(d)) % 10 == 0
    )


def private_terms(raw: str | None = None) -> list[str]:
    raw = os.environ.get(TERMS_ENV, "") if raw is None else raw
    return [t.strip() for t in re.split(r"[\n,]", raw) if len(t.strip()) >= 3]


def _mask(text: str) -> str:
    return text if len(text) <= 4 else text[:2] + "…" + text[-2:]


def scan_text(path: str, text: str, config: dict, terms: list[str]) -> list[Finding]:
    found = []
    domains = {d.lower() for d in config.get("email_domains", [])}
    hosts = {h.lower() for h in config.get("hosts", [])}
    term_res = [
        (i, re.compile(r"(?<!\w)" + re.escape(t) + r"(?!\w)", re.IGNORECASE))
        for i, t in enumerate(terms, 1)
    ]
    for no, line in enumerate(text.splitlines(), 1):
        for rule, rx in PATTERNS.items():
            for m in rx.finditer(line):
                hit = m.group(0)
                if rule == "email" and m.group(1).lower() in domains:
                    continue
                if rule == "internal_host" and (hit.lower() in hosts or hit.lower().endswith(tuple("." + h for h in hosts))
                                                or _FILE_NAME.search(line[max(m.start() - 1, 0):m.end() + 6])):  # fmt: skip
                    continue
                if rule == "tckn" and not tckn_valid(hit):
                    continue
                if rule == "iban" and not iban_valid(hit):
                    continue
                if rule == "card" and not luhn_valid(hit):
                    continue
                found.append(
                    Finding(
                        path,
                        no,
                        rule,
                        hit if rule in ("internal_host", "marking", "copyright") else _mask(hit),
                    )
                )
        for i, rx in term_res:
            if rx.search(line):
                found.append(Finding(path, no, "private_term", f"term #{i}"))
    return found


def _allowed(f: Finding, config: dict) -> bool:
    return any(
        a["rule"] == f.rule and fnmatch.fnmatch(f.path, a["path"]) for a in config.get("allow", [])
    )


def tracked_files(root: Path = ROOT) -> list[Path]:
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=root, capture_output=True, check=True
    ).stdout
    return [root / p for p in out.decode().split("\0") if p]


def check_plugins(root: Path, config: dict) -> list[Finding]:
    found = []
    for name, rule in (config.get("private_plugins") or {}).items():
        folder = root / "plugins" / name
        files = sorted(p for p in folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
        rel = [str(p.relative_to(root)) for p in files]
        if rel != [f"plugins/{name}/__init__.py"]:
            found.append(
                Finding(
                    f"plugins/{name}",
                    0,
                    "private_plugin",
                    f"a stub is one __init__.py, found {rel}",
                )
            )
        elif files[0].stat().st_size > rule["max_bytes"]:
            found.append(
                Finding(
                    rel[0],
                    0,
                    "private_plugin",
                    f"{files[0].stat().st_size} bytes > {rule['max_bytes']}",
                )
            )
    return found


def scan(files: list[Path], root: Path = ROOT, *, config: dict | None = None,
         terms: list[str] | None = None) -> tuple[list[Finding], int]:  # fmt: skip
    """(findings, files read). Binary and oversized files are skipped."""
    config = yaml.safe_load(CONFIG.read_text(encoding="utf-8")) if config is None else config
    terms = private_terms() if terms is None else terms
    skip = config.get("skip", [])
    found, read = [], 0
    for path in files:
        try:
            rel = str(path.resolve().relative_to(root.resolve()))
        except ValueError:
            rel = str(path)
        if (
            any(fnmatch.fnmatch(rel, s) for s in skip)
            or not path.is_file()
            or path.stat().st_size > MAX_BYTES
        ):
            continue
        data = path.read_bytes()
        if b"\0" in data[:8192]:
            continue
        read += 1
        found += scan_text(rel, data.decode("utf-8", errors="replace"), config, terms)
        found += [Finding(rel, 0, f.rule, f.detail + " in the file's path") for f in scan_text(rel, rel, config, terms)
                  if f.rule == "private_term"]  # fmt: skip
    found += check_plugins(root, config)
    return [f for f in found if not _allowed(f, config)], read


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--path", type=Path, action="append", default=[],
                        help="Also scan this folder (reports, change flows), tracked or not.")  # fmt: skip
    args = parser.parse_args(argv)
    sys.path.insert(0, str(ROOT))
    from ecvt.llm import load_env

    load_env()  # ECVT_PRIVATE_TERMS may live in .env, like the API key
    files = tracked_files()
    for folder in args.path:
        files += [p for p in folder.rglob("*") if p.is_file()]
    terms = private_terms()
    found, read = scan(files, terms=terms)
    for f in found:
        print(f)
    print(
        f"{read} files · {len(terms)} private term(s)"
        + ("" if terms else f" (none set: {TERMS_ENV})")
    )
    if found:
        print(f"LEAKS {len(found)}")
        return 1
    print("PRIVACY CLEAN")
    return 0


if __name__ == "__main__":
    sys.exit(main())
