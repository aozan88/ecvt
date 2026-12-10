"""Milestone gate checker (Master Plan v7, M0-T5).

Usage: python scripts/gate_check.py M0 [--verbose] [--only G0-1,G0-3] [--pre-tag]

Reads gates/<milestone>.yaml, runs each check from the repo root and prints a
PASS / FAIL / SKIP table. Exit code: 0 = all PASS, 1 = any FAIL, 2 = no FAIL
but some SKIP (gate not closable until the skipped checks run).

Check fields:
  id, desc, cmd          required; cmd runs under bash -c
  expect_exit            default 0
  expect_stdout          substring that must appear in stdout
  requires_env           env vars that must be set, else SKIP
  requires_spend         spend settings that must be on (ADR 0031), else SKIP
  timeout                seconds, default 60

A tag check is one whose cmd reads `git ls-remote --tags … refs/tags/…`. The rule
(gates/README.md): before the tag, every other check PASSes (`--pre-tag` skips the tag
checks and says so); after the tag, the gate runs again and the full PASS is recorded.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def is_tag_check(check: dict) -> bool:
    return "ls-remote" in check["cmd"] and "refs/tags/" in check["cmd"]


def run_check(check: dict, pre_tag: bool = False) -> tuple[str, str, float]:
    if pre_tag and is_tag_check(check):
        return "SKIP", "pre-tag run: the tag follows this PASS; run the gate again after it", 0.0
    missing = [v for v in check.get("requires_env", []) if not os.environ.get(v)]
    if missing:
        return "SKIP", f"missing env: {', '.join(missing)}", 0.0
    if check.get("requires_spend"):
        from ecvt.settings import spend_allowed

        off = [k for k in check["requires_spend"] if not spend_allowed(k)]
        if off:
            return "SKIP", f"spend off: {', '.join(f'spend.{k}' for k in off)} (ADR 0031)", 0.0

    start = time.monotonic()
    try:
        # -e and pipefail, so a failing step fails the check. Without them the
        # exit status was the last command's, and most checks end in an echo:
        # G1-4 and G2-4 ran the eval runner, then `echo "EVALS MEET BAR"`, and
        # passed with the runner exiting 1 below the bar. -u stays off — a
        # check reading an unset variable is a check bug to fix, not a reason
        # for the gate to stop here.
        proc = subprocess.run(
            ["bash", "-e", "-o", "pipefail", "-c", check["cmd"]],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=check.get("timeout", 60),
            check=False,
        )
    except subprocess.TimeoutExpired:
        return "FAIL", "timeout", time.monotonic() - start
    elapsed = time.monotonic() - start

    out = (proc.stdout + proc.stderr).strip()
    tail = out.splitlines()[-1] if out else ""
    if proc.returncode != check.get("expect_exit", 0):
        return "FAIL", f"exit {proc.returncode}: {tail}"[:120], elapsed
    want = check.get("expect_stdout")
    if want is not None and str(want) not in proc.stdout:
        return "FAIL", f"stdout missing {want!r}: {tail}"[:120], elapsed
    return "PASS", tail[:120], elapsed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("milestone", help="e.g. M0")
    parser.add_argument("--verbose", "-v", action="store_true", help="show detail column")
    parser.add_argument(
        "--only",
        help="Comma-separated check ids to run (e.g. the free ones). The verdict then "
        "covers only those checks; a gate closes on a full run.",
    )
    parser.add_argument(
        "--pre-tag",
        action="store_true",
        help="Skip the tag checks (the tag comes after this run). The verdict says so; "
        "the gate closes on a full run after the tag.",
    )
    parser.add_argument(
        "--format",
        choices=("table", "plain"),
        default="table",
        help="table = markdown (default); plain = text that pastes into Google Docs.",
    )
    args = parser.parse_args()

    # Before any requires_env test. The gate reads os.environ directly, so with
    # the key in .env — where the project tells people to keep it — it skipped
    # five of G2's nine checks and still printed a result, which is how a gate
    # reports a milestone as not closable for the wrong reason.
    sys.path.insert(0, str(ROOT))
    from ecvt.llm import load_env

    load_env()

    gate_file = ROOT / "gates" / f"{args.milestone.upper()}.yaml"
    if not gate_file.exists():
        print(f"No gate file: {gate_file.relative_to(ROOT)}", file=sys.stderr)
        return 1
    spec = yaml.safe_load(gate_file.read_text(encoding="utf-8"))

    checks = spec["checks"]
    if args.only:
        wanted = {c.strip() for c in args.only.split(",") if c.strip()}
        unknown = wanted - {c["id"] for c in checks}
        if unknown:
            print(f"Unknown check id(s): {', '.join(sorted(unknown))}", file=sys.stderr)
            return 1
        checks = [c for c in checks if c["id"] in wanted]

    rows = []
    for check in checks:
        status, detail, secs = run_check(check, args.pre_tag)
        rows.append((check["id"], check["desc"], status, secs, detail))

    if args.format == "table":
        print(f"Gate {spec['gate']} · {spec['milestone']}\n")
        print(f"| ID | Check | Result | s |{' Detail |' if args.verbose else ''}")
        print(f"|---|---|---|---|{'---|' if args.verbose else ''}")
        for cid, desc, status, secs, detail in rows:
            extra = f" {detail.replace('|', '/')} |" if args.verbose else ""
            print(f"| {cid} | {desc} | {status} | {secs:.1f} |{extra}")
    else:
        # Plain text pastes cleanly into Google Docs, where a markdown table
        # arrives as a wall of pipe characters rather than a table.
        print(f"Gate {spec['gate']} · {spec['milestone']}")
        for cid, desc, status, secs, detail in rows:
            print(f"  {status:4}  {cid}  {desc} ({secs:.1f}s)")
            if args.verbose and detail:
                print(f"            {detail}")

    statuses = [r[2] for r in rows]
    n_pass, n_fail, n_skip = (statuses.count(s) for s in ("PASS", "FAIL", "SKIP"))
    verdict = "PASS" if n_pass == len(statuses) else ("FAIL" if n_fail else "INCOMPLETE")
    skipped_tags = [c["id"] for c in checks if args.pre_tag and is_tag_check(c)]
    if verdict == "INCOMPLETE" and skipped_tags and n_pass + len(skipped_tags) == len(statuses):
        verdict = "PASS BEFORE THE TAG"
    partial = f" — partial run: {args.only}" if args.only else ""
    print(f"\n{spec['gate']}: {verdict} ({n_pass} pass · {n_fail} fail · {n_skip} skip){partial}")
    if skipped_tags:
        print(f"pre-tag run: {', '.join(skipped_tags)} skipped. Tag, then run the gate again "
              "without --pre-tag and record the full PASS.")  # fmt: skip
    return {"PASS": 0, "PASS BEFORE THE TAG": 0, "FAIL": 1}.get(verdict, 2)


if __name__ == "__main__":
    sys.exit(main())
