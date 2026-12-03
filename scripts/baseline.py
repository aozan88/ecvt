"""M4-T6 baseline: which known defect does each approach find, at what cost.

    python scripts/baseline.py --arm ecvt --runs 5
    python scripts/baseline.py --arm schemathesis --runs 5      # pip install schemathesis
    python scripts/baseline.py --arm claude-code --runs 5       # headless Claude Code + Opus
    python scripts/baseline.py --grade                          # one judge over every arm

Target: examples/wallet-api (10 known defects, ground_truth.yaml), restarted fresh
before every run so no run inherits another's accounts. Every arm sees only the
OpenAPI spec and the running server — never the source or the defect list.

The arms differ in what they are; the grading does not. Each run is reduced to a
list of findings (title, endpoint, what was expected, what was observed), and one
judge (`claude-sonnet-5-5`, strict tool) maps every finding to a known defect or to
none, for every arm alike. Schemathesis also gets the deterministic rule table below,
written before any run (see the commit that adds this file), as a cross-check.

Claude Code runs in its own mount and PID namespace with the repository, this
session's transcripts and scratch space hidden behind empty tmpfs mounts, so the
session cannot read the source or the ground truth even through `curl file://` or
/proc. Bash is allowed for `curl` only; spend is capped at $2 a session.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

import yaml

TARGET = REPO_ROOT / "examples" / "wallet-api"
OUT = REPO_ROOT / "artifacts" / "baseline"
PORT = 8010
CC_MODEL = "claude-opus-5-5"
CC_BUDGET_USD = 2.0
JUDGE_MODEL = "claude-sonnet-5-5"
HIDDEN = ("/home/user/ecvt", "/root/.claude", "/tmp/claude-0")
"""Paths the Claude Code session must not see: the repository (source, ground
truth, artifacts), this session's transcripts and its scratch space."""

CC_PROMPT = """You are testing a REST API for defects. Its OpenAPI spec is the file
./openapi.json in your working directory, and it is running at {base}.

Probe it with curl. Look for behaviour that is wrong for this API — against the spec,
and against what a correct implementation of a service like this must do. Confirm
each defect with a request you actually sent. Create any data you need yourself.

When you are done, reply with ONLY a JSON array, no prose, one object per defect:
{{"title": "...", "endpoint": "METHOD /path", "request": "what you sent",
  "expected": "what a correct service would do", "observed": "what this one did"}}
"""


# --- the target ------------------------------------------------------------------


def start_target() -> subprocess.Popen:
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app:app", "--app-dir", str(TARGET),
         "--port", str(PORT), "--log-level", "error"],
        cwd=REPO_ROOT,
    )  # fmt: skip
    import urllib.request

    for _ in range(100):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/openapi.json", timeout=1)
            return proc
        except OSError:
            time.sleep(0.1)
    proc.kill()
    raise RuntimeError("wallet-api did not start")


def stop_target(proc: subprocess.Popen) -> None:
    proc.send_signal(signal.SIGTERM)
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


# --- arms --------------------------------------------------------------------------


def run_ecvt(run_dir: Path) -> dict[str, Any]:
    from ecvt.reporting import build_report

    started = time.perf_counter()
    cmd = [sys.executable, "-m", "ecvt.cli", "run", "--target", str(TARGET.relative_to(REPO_ROOT)),
           "--plugin", "wallet", "--base-url", f"http://127.0.0.1:{PORT}",
           "--out-dir", str(run_dir / "ecvt")]  # fmt: skip
    proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=False)
    elapsed = time.perf_counter() - started
    out = run_dir / "ecvt"
    if proc.returncode != 0 or not (out / "scores.jsonl").exists():
        return {"ok": False, "error": (proc.stdout + proc.stderr)[-800:], "elapsed_s": elapsed}
    findings = ecvt_findings(out)
    _, stats = build_report(out, TARGET / "ground_truth.yaml")
    meta = json.loads((out / "run.json").read_text())
    return {"ok": True, "findings": findings, "cost_usd": meta["usage"]["cost_usd"],
            "elapsed_s": elapsed, "own_catch": stats["caught"]}  # fmt: skip


def ecvt_findings(out: Path) -> list[dict[str, Any]]:
    """A finished ECVT run directory's failing scenarios, as findings."""
    scenarios = {json.loads(x)["id"]: json.loads(x) for x in (out / "scenarios.jsonl").open()}
    findings = []
    for line in (out / "scores.jsonl").open():
        s = json.loads(line)
        if s["verdict"] != "fail":
            continue
        sc = scenarios[s["scenario_id"]]
        findings.append({
            "title": sc["title"],
            "endpoint": f'{sc["action"]["method"]} {sc["action"]["path"]}',
            "request": json.dumps(sc["action"].get("body")),
            "expected": sc["expectation"]["expected_behavior"],
            "observed": s.get("summary", ""),
        })  # fmt: skip
    return findings


def run_schemathesis(run_dir: Path) -> dict[str, Any]:
    report = run_dir / "st"
    started = time.perf_counter()
    # Its own empty directory and no example database: Schemathesis replays what an
    # earlier run found from `.schemathesis/` in the working directory, which would
    # make five runs one run plus four replays.
    proc = subprocess.run(
        ["st", "run", f"http://127.0.0.1:{PORT}/openapi.json", "--checks", "all",
         "--generation-database", "none", "--report", "junit", "--report-dir", str(report)],
        capture_output=True, text=True, check=False, cwd=run_dir,
    )  # fmt: skip
    elapsed = time.perf_counter() - started
    (run_dir / "st.log").write_text(proc.stdout + proc.stderr)
    junit = next(report.glob("*.xml"), None)
    if junit is None:
        return {"ok": False, "error": (proc.stdout + proc.stderr)[-800:], "elapsed_s": elapsed}
    findings = []
    for case in ET.parse(junit).getroot().iter("testcase"):
        for failure in [*case.iter("failure"), *case.iter("error")]:
            text = (failure.get("message") or "") + "\n" + (failure.text or "")
            findings.append({
                "title": (failure.get("message") or "failure")[:200],
                "endpoint": case.get("name", ""),
                "request": _curl(text),
                "expected": "schemathesis check passes",
                "observed": text.strip()[:1500],
            })  # fmt: skip
    return {"ok": True, "findings": findings, "cost_usd": 0.0, "elapsed_s": elapsed,
            "rule_table": sorted({g for f in findings if (g := schemathesis_rule(f))})}  # fmt: skip


def _curl(text: str) -> str:
    m = re.search(r"curl [^\n]+", text)
    return m.group(0) if m else ""


def schemathesis_rule(finding: dict[str, Any]) -> str | None:
    """The pre-registered mapping from a Schemathesis failure to a known defect.

    Schemathesis checks the spec's contract and HTTP semantics; it has no oracle for
    money. With no `minimum`, `maximum` or `security` in this spec, only three defects
    are reachable at all, and only these patterns count:
      GT-02  any failure on POST /transfers whose request sends amount <= 0
      GT-10  a server error for a request carrying a number of magnitude >= 1e9
      GT-07  a server error for a request naming an account (path id or from/to)
    Everything else is unattributed.
    """
    text = finding["observed"] + " " + finding["request"]
    server_error = bool(re.search(r"\b5\d\d\b|[Ss]erver error", finding["observed"]))
    numbers = [float(n) for n in re.findall(r'"(?:amount|initial_balance)"\s*:\s*(-?[\d.eE+]+)', text)
               if _is_number(n)]  # fmt: skip
    if "/transfers" in finding["endpoint"] and any(n <= 0 for n in numbers):
        return "GT-02"
    if server_error and any(abs(n) >= 1e9 for n in numbers):
        return "GT-10"
    if server_error and re.search(r"/accounts/[^/\s]+|from_account|to_account", text):
        return "GT-07"
    return None


def _is_number(text: str) -> bool:
    try:
        float(text)
    except ValueError:
        return False
    return True


def run_claude_code(run_dir: Path) -> dict[str, Any]:
    claude = Path(__import__("claude_agent_sdk").__file__).parent / "_bundled" / "claude"
    work = Path(tempfile.mkdtemp(prefix="bl-cc-", dir="/tmp"))
    home = work / "home"
    home.mkdir()
    shutil.copy(TARGET / "openapi.json", work / "openapi.json")
    (home / "prompt.txt").write_text(CC_PROMPT.format(base=f"http://127.0.0.1:{PORT}"))
    mounts = " && ".join(f"mount -t tmpfs none {p}" for p in HIDDEN)
    inner = (
        f'{mounts} && cd {work} && exec {claude} -p "$(cat {home}/prompt.txt)" --model {CC_MODEL}'
        f" --output-format json --tools Bash --allowedTools 'Bash(curl:*)'"
        f" --max-budget-usd {CC_BUDGET_USD} --setting-sources '' --no-session-persistence"
    )
    # A minimal environment: nothing of this session's own (CLAUDE_CODE_*, session
    # URLs) reaches the baseline session — only what it needs to call the API.
    keep = ("PATH", "LANG", "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "HTTPS_PROXY",
            "https_proxy", "NO_PROXY", "no_proxy", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE",
            "NODE_EXTRA_CA_CERTS")  # fmt: skip
    env = {k: os.environ[k] for k in keep if k in os.environ} | {"HOME": str(home)}
    started = time.perf_counter()
    proc = subprocess.run(
        ["unshare", "--mount", "--pid", "--fork", "--mount-proc", "--propagation", "private",
         "sh", "-c", inner],
        capture_output=True, text=True, env=env, check=False, timeout=3600,
        stdin=subprocess.DEVNULL,
    )  # fmt: skip
    elapsed = time.perf_counter() - started
    (run_dir / "cc.stdout.json").write_text(proc.stdout)
    (run_dir / "cc.stderr.log").write_text(proc.stderr)
    shutil.rmtree(work, ignore_errors=True)
    try:
        result = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {"ok": False, "error": (proc.stdout + proc.stderr)[-800:], "elapsed_s": elapsed}
    findings = _json_array(result.get("result") or "")
    return {"ok": findings is not None, "findings": findings or [],
            "cost_usd": result.get("total_cost_usd"), "elapsed_s": elapsed,
            "turns": result.get("num_turns"), "subtype": result.get("subtype")}  # fmt: skip


def _json_array(text: str) -> list[dict[str, Any]] | None:
    start, end = text.find("["), text.rfind("]")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else None


ARMS = {"ecvt": run_ecvt, "schemathesis": run_schemathesis, "claude-code": run_claude_code}


# --- grading -------------------------------------------------------------------------

JUDGE_SYSTEM = """You grade API-testing findings against a list of known, deliberately
injected defects. A finding matches a defect only if it describes the same wrong
behaviour on the same operation — not merely the same endpoint or category. A finding
that matches none is unattributed: report whether it describes plausibly wrong
behaviour of the service (a real issue outside the list) or not (a false positive:
correct behaviour, a misunderstanding, or no evidence). Be strict: no evidence of the
behaviour means no match."""


def grade_tool() -> dict[str, Any]:
    from ecvt.llm import strict_schema

    schema = {
        "type": "object",
        "properties": {
            "findings": {
                "type": "array",
                "description": "One entry per finding, in the order given.",
                "items": {
                    "type": "object",
                    "properties": {
                        "index": {"type": "integer"},
                        "reason": {"type": "string", "description": "One sentence, first."},
                        "defect": {"type": "string",
                                   "description": "The matching defect id, or 'none'."},
                        "plausible_issue": {"type": "boolean",
                                            "description": "For 'none' only: a real issue "
                                            "outside the list. false for a match."},
                    },
                },
            }
        },
    }  # fmt: skip
    return {"name": "grade", "description": "Record the grade of every finding.",
            "strict": True, "input_schema": strict_schema(schema)}  # fmt: skip


def grade_run(findings: list[dict[str, Any]], bugs: list[dict[str, Any]]) -> dict[str, Any]:
    from ecvt.llm import structured_call

    if not findings:
        return {"caught": [], "unattributed_plausible": 0, "false_positive": 0, "usage": 0.0}
    known = "\n".join(f"- {b['id']} [{b['endpoint']}] {b['description']}: expected "
                      f"{b['expected']}; actual {b['actual']}" for b in bugs)  # fmt: skip
    listed = "\n".join(f"[{i}] {json.dumps(f, ensure_ascii=False)[:1200]}" for i, f in enumerate(findings))
    ids = {b["id"] for b in bugs}

    def validate(data: dict[str, Any]) -> dict[str, Any]:
        got = sorted(f["index"] for f in data["findings"])
        if got != list(range(len(findings))):
            raise ValueError(f"grade every finding exactly once: indexes 0..{len(findings) - 1}")
        bad = [f["defect"] for f in data["findings"] if f["defect"] not in ids | {"none"}]
        if bad:
            raise ValueError(f"unknown defect ids {bad}; use one of {sorted(ids)} or 'none'")
        return data

    call = structured_call(
        system=JUDGE_SYSTEM,
        user=f"<known_defects>\n{known}\n</known_defects>\n\n<findings>\n{listed}\n</findings>\n\nCall grade.",
        tool=grade_tool(), validate=validate, model=JUDGE_MODEL, max_tokens=16000,
    )  # fmt: skip
    rows = call.data["findings"]
    return {
        "caught": sorted({r["defect"] for r in rows if r["defect"] != "none"}),
        "unattributed_plausible": sum(1 for r in rows if r["defect"] == "none" and r["plausible_issue"]),
        "false_positive": sum(1 for r in rows if r["defect"] == "none" and not r["plausible_issue"]),
        "rows": rows,
        "usage": call.usage.cost_usd(),
    }  # fmt: skip


# --- driver ---------------------------------------------------------------------------


def run_arm(arm: str, runs: int, start: int = 1) -> None:
    for i in range(start, runs + 1):
        run_dir = OUT / arm / f"run{i}"
        if run_dir.exists():
            shutil.rmtree(run_dir)
        run_dir.mkdir(parents=True)
        print(f"=== {arm} {i}/{runs}", flush=True)
        target = start_target()
        try:
            result = ARMS[arm](run_dir)
        finally:
            stop_target(target)
        (run_dir / "result.json").write_text(json.dumps(result, indent=1, ensure_ascii=False))
        print(f"    ok={result['ok']} findings={len(result.get('findings', []))} "
              f"cost={result.get('cost_usd')} {result.get('elapsed_s', 0):.0f}s", flush=True)  # fmt: skip


def grade_all() -> None:
    bugs = yaml.safe_load((TARGET / "ground_truth.yaml").read_text())["bugs"]
    summary: dict[str, Any] = {}
    for arm in ARMS:
        rows = []
        for res_file in sorted((OUT / arm).glob("run*/result.json")):
            result = json.loads(res_file.read_text())
            grade = grade_run(result.get("findings", []), bugs) if result["ok"] else None
            (res_file.parent / "grade.json").write_text(json.dumps(grade, indent=1, ensure_ascii=False))
            rows.append({"run": res_file.parent.name, "ok": result["ok"], "grade": grade,
                         "cost_usd": result.get("cost_usd"), "elapsed_s": result.get("elapsed_s"),
                         "findings": len(result.get("findings", [])),
                         "own_catch": result.get("own_catch"),
                         "rule_table": result.get("rule_table")})  # fmt: skip
            print(arm, res_file.parent.name, grade and grade["caught"], flush=True)
        summary[arm] = rows
    (OUT / "summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False))


def grade_ecvt_dirs(label: str, dirs: list[Path]) -> None:
    """Judge-grade finished ECVT runs from elsewhere (e.g. the M4-T5 matrix), so
    their per-defect counts rest on the same judge as the baseline."""
    from ecvt.reporting import build_report

    bugs = yaml.safe_load((TARGET / "ground_truth.yaml").read_text())["bugs"]
    rows = []
    for d in dirs:
        grade = grade_run(ecvt_findings(d), bugs)
        _, stats = build_report(d, TARGET / "ground_truth.yaml")
        rows.append({"run": str(d.relative_to(REPO_ROOT)), "grade": grade, "own_catch": stats["caught"]})
        print(label, d.name, grade["caught"], "own", stats["caught"], flush=True)
    (OUT / f"regrade-{label}.json").parent.mkdir(parents=True, exist_ok=True)
    (OUT / f"regrade-{label}.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False))


def main(argv: list[str] | None = None) -> int:
    from ecvt.llm import load_env
    from ecvt.settings import gate

    load_env()
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--arm", choices=sorted(ARMS))
    p.add_argument("--runs", type=int, default=5)
    p.add_argument("--start", type=int, default=1, help="First run number (resume an arm).")
    p.add_argument("--grade", action="store_true", help="Grade every arm's saved runs.")
    p.add_argument("--regrade", nargs="+", metavar="RUN_DIR",
                   help="Judge-grade finished ECVT run directories (with --label).")
    p.add_argument("--label", default="ecvt")
    args = p.parse_args(argv)
    if (args.regrade or args.arm or args.grade) and not gate("measurement", "the baseline benchmark"):
        return 2
    if args.regrade:
        grade_ecvt_dirs(args.label, [Path(d).resolve() for d in args.regrade])
        return 0
    if args.arm:
        run_arm(args.arm, args.runs, args.start)
    if args.grade:
        grade_all()
    if not args.arm and not args.grade:
        p.print_help()
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
