"""Every published figure, reproduced with one command (M7-T4, gate G7).

    python scripts/reproduce.py --list                    # figures, docs, cost ($0)
    python scripts/reproduce.py change-impact-v1          # print the steps ($0)
    python scripts/reproduce.py change-impact-v1 --run    # run them, stop at the first failure
    python scripts/reproduce.py --check                   # registry matches docs and scripts ($0)

A figure is a table published in README.md or docs/09-evaluation/. Its steps are the
measurement scripts' own commands, in order (measure, grade, report); this file only
chains them. Paid steps stay behind the scripts' spend gate (ADR 0031): with spend off
they refuse and `--run` stops there. Every measurement doc names its figures in
`<!-- reproduce: python scripts/reproduce.py <id> -->` lines (the README and the case
study only cite them), and `--check` fails when a doc, a script or a flag a step uses
is missing.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = "python"
MARK = re.compile(r"<!-- reproduce: python scripts/reproduce\.py ([\w-]+)")
WALLET = "wallet-api up: uvicorn app:app --app-dir examples/wallet-api --port 8000"


@dataclass(frozen=True)
class Figure:
    what: str
    doc: str | None  # None: measured, report pending
    steps: list[list[str]]
    cost: str
    needs: list[str] = field(default_factory=list)


def _bench(*args: str) -> list[str]:
    return [PY, "scripts/change_benchmark.py", *args]


INJECT = ("override", "fence", "claim")

FIGURES: dict[str, Figure] = {
    "gate-g4": Figure(
        "catch rate, Manager vs fixed chain, n = 10, judge-graded (README Status)",
        "README.md",
        [[PY, "scripts/gate_check.py", "M4", "--only", "G4-1,G4-2,G4-3", "-v"]],
        "~$0.5",
        ["spend.measurement"],
    ),
    "baseline": Figure(
        "ECVT vs Schemathesis vs Claude Code + Opus, known defects caught",
        "docs/09-evaluation/baseline.md",
        [
            [PY, "scripts/baseline.py", "--arm", "ecvt", "--runs", "5"],
            [PY, "scripts/baseline.py", "--arm", "schemathesis", "--runs", "5"],
            [PY, "scripts/baseline.py", "--arm", "claude-code", "--runs", "5"],
            [PY, "scripts/baseline.py", "--grade"],
        ],
        "~$1.2",
        ["spend.measurement", "pip install schemathesis", "claude CLI (Opus arm)"],
    ),
    "explorer": Figure(
        "ECVT's 20 judge-graded chain runs: defects caught, findings, false positives",
        "docs/09-evaluation/baseline.md",
        [[PY, "scripts/export_explorer.py", "--recount"]],
        "$0 (recounts the published runs; the runs themselves: gate-g4 and baseline)",
    ),
    "model-matrix": Figure(
        "a03 on Haiku / Sonnet / Opus, catch rate and cost",
        "docs/09-evaluation/model-matrix.md",
        [
            [PY, "scripts/n_run.py", "--runs", "5", "--label", f"matrix-{m}", "--plugin", "wallet",
             "--scenario-model", f"claude-{m}-5-5"]
            for m in ("haiku", "sonnet", "opus")
        ],
        "~$1.5",
        ["spend.measurement", WALLET],
    ),
    "change-impact-v1": Figure(
        "API / config / business-rule changes: selection P / R, new-case R, clean and injected",
        "docs/09-evaluation/change-impact-v1.md",
        [
            _bench("--arm", "walk", "--runs", "1"),
            _bench("--arm", "ecvt", "--runs", "10"),
            _bench("--arm", "opus", "--runs", "10"),
            *[_bench("--arm", "walk", "--runs", "1", "--inject", i) for i in INJECT],
            *[_bench("--arm", "ecvt", "--runs", "10", "--inject", i) for i in INJECT],
            _bench("--grade"),
            _bench("--report"),
        ],
        "~$12",
        ["spend.measurement", "claude CLI (Opus arm)"],
    ),
    "change-impact-v2": Figure(
        "schema / decision / integration changes: selection, rules, new cases",
        "docs/09-evaluation/change-impact-v2.md",
        [
            _bench("--set", "v2", "--arm", "walk", "--runs", "1"),
            _bench("--set", "v2", "--arm", "ecvt", "--runs", "10"),
            _bench("--set", "v2", "--arm", "opus", "--runs", "10"),
            _bench("--set", "v2", "--grade"),
            _bench("--set", "v2", "--report"),
        ],
        "~$6",
        ["spend.measurement", "claude CLI (Opus arm)"],
    ),
    "hybrid": Figure(
        "M7 selection: walk / candidates / hybrid / ECVT, v1 + v2, n = 10 (M7-C)",
        "docs/09-evaluation/hybrid-selection.md",
        [
            _bench("--set", "all", "--out", "artifacts/change-m7c", "--arm", "walk", "--runs", "1"),
            _bench("--set", "all", "--out", "artifacts/change-m7c", "--arm", "ecvt", "--runs", "10"),
            _bench("--set", "all", "--out", "artifacts/change-m7c", "--arm", "hybrid", "--runs", "10"),
            _bench("--set", "all", "--out", "artifacts/change-m7c", "--grade"),
            _bench("--set", "all", "--out", "artifacts/change-m7c", "--report"),
        ],
        "~$0.7",
        ["spend.measurement"],
    ),
    "knowledge": Figure(
        "a09 Knowledge on the wallet: hints on/off over the same ECVT answers, n = 10",
        "docs/09-evaluation/knowledge.md",
        [
            _bench("--set", "all", "--out", "artifacts/change-m7c", "--arm", "ecvt", "--runs", "10"),
            _bench("--set", "all", "--out", "artifacts/change-m7c", "--grade"),
            [PY, "scripts/knowledge_benchmark.py", "all", "--set", "all", "--out", "artifacts/change-m7c"],
        ],
        "~$0.5 (the ECVT arm; the knowledge step is $0)",
        ["spend.measurement"],
    ),
    "router": Figure(
        "change router on the 8 changes, n = 10: rules beside the constant "
        "(ADR 0043; rules+check removed, ADR 0053)",
        "docs/09-evaluation/change-impact-m7.md",
        [[PY, "scripts/route_benchmark.py", "--runs", "10", "--label", "m7c-router", "--set", "all"]],
        "~$0.4",
        ["spend.measurement"],
    ),
    "a03-eval": Figure(
        "a03 eval, 3 runs (M7-C; Haiku judge, fallback on refusal — #140)",
        "docs/09-evaluation/change-impact-m7.md",
        [[PY, "scripts/eval_runner.py", "agents/a03_scenario_generator/eval_dataset.jsonl", "--runs", "3",
          "--out", "artifacts/a03-m7c.json"]],
        "~$0.17",
        ["spend.measurement"],
    ),
    "ikys-m7": Figure(
        "IKYS walk, hybrid and model, n = 10 (M7-D), aggregate rates only",
        "docs/09-evaluation/hybrid-selection.md",
        [
            [PY, "scripts/private_replay.py", "MANIFEST", "--runs", "1"],
            [PY, "scripts/private_replay.py", "MANIFEST", "--model", "--hybrid", "--runs", "10", "--rates", "RATES_HYBRID", "--out", "REPLAY_HYBRID"],
            [PY, "scripts/private_replay.py", "MANIFEST", "--model", "--runs", "10", "--rates", "RATES", "--out", "REPLAY_MODEL"],
        ],
        "~$0.4",
        ["spend.measurement", "the private manifest (outside this repository): --manifest"],
    ),
    "ikys-knowledge": Figure(
        "IKYS a09 time-ordered, hints on / off over ikys-m7's model run (M7-D), aggregate rates only",
        "docs/09-evaluation/knowledge.md",
        [[PY, "scripts/private_replay.py", "MANIFEST", "--knowledge", "REPLAY_MODEL", "--rates", "KNOWLEDGE"]],
        "$0",
        ["ikys-m7's model run (REPLAY_MODEL)", "the private manifest (outside this repository): --manifest"],
    ),
    "ikys-replay": Figure(
        "seven real changes of a private system, aggregate rates only",
        "docs/09-evaluation/ikys-replay.md",
        [
            [PY, "scripts/private_replay.py", "MANIFEST", "--runs", "1"],
            [PY, "scripts/private_replay.py", "MANIFEST", "--model", "--runs", "3", "--rates", "RATES"],
        ],
        "~$0.07",
        ["spend.measurement", "the private manifest (outside this repository): --manifest"],
    ),
    "real-repo": Figure(
        "a second real repository's own tests, walk and model n = 10 (M8-T12, ADR 0054), aggregate rates only",
        "docs/09-evaluation/real-repo.md",
        [
            [PY, "scripts/real_repo.py", "MANIFEST", "--select"],
            [PY, "scripts/real_repo.py", "MANIFEST", "--runs", "1"],
            [PY, "scripts/real_repo.py", "MANIFEST", "--model", "--runs", "10"],
            [PY, "scripts/real_repo.py", "MANIFEST", "--score", "--rates", "REAL_RATES"],
        ],
        "~$0.5",
        ["spend.measurement", "the working folder's real-repo.yaml (outside both repositories): --manifest"],
    ),
    "a09-eval": Figure(
        "a09 Knowledge eval cases (bar 80%)",
        "agents/a09_knowledge/eval_dataset.jsonl",
        [[PY, "scripts/eval_runner.py", "agents/a09_knowledge/eval_dataset.jsonl"]],
        "$0",
    ),
}

# Where a private figure's outputs go: beside the manifest, never in this repository.
BESIDE = {"RATES": "replay/rates.json", "RATES_HYBRID": "replay/rates-hybrid.json",
          "REPLAY_MODEL": "replay-model", "REPLAY_HYBRID": "replay-hybrid", "KNOWLEDGE": "knowledge.json",
          "REAL_RATES": "real-repo-rates.json"}  # fmt: skip
PLACEHOLDERS = {"MANIFEST", *BESIDE}
# Docs that only cite figures published elsewhere (each linked to its source doc).
NOT_FIGURES = {"README.md", "case-study.md"}


def resolve(step: list[str], manifest: Path | None) -> list[str]:
    out = []
    for arg in step:
        if arg == "MANIFEST":
            if manifest is None:
                raise SystemExit("this figure reads the private manifest: give --manifest PATH")
            arg = str(manifest)
        elif arg in BESIDE:
            arg = str((manifest or Path(".")).parent / BESIDE[arg])
        out.append(arg)
    return out


def _help(script: str) -> str:
    proc = subprocess.run(
        [sys.executable, script, "--help"], cwd=ROOT, capture_output=True, text=True, check=False
    )
    return proc.stdout + proc.stderr


def check() -> list[str]:
    """What is wrong with the registry: docs without a marker, missing scripts or flags."""
    problems, helps = [], {}
    for fid, fig in FIGURES.items():
        if fig.doc and not (ROOT / fig.doc).exists():
            problems.append(f"{fid}: {fig.doc} does not exist")
        for step in fig.steps:
            script = step[1]
            if not (ROOT / script).exists():
                problems.append(f"{fid}: {script} does not exist")
                continue
            text = helps.setdefault(script, _help(script))
            for flag in (a for a in step[2:] if a.startswith("--")):
                if not re.search(rf"(?<![\w-]){re.escape(flag)}(?![\w-])", text):
                    problems.append(f"{fid}: {script} has no {flag}")
    for doc in sorted((ROOT / "docs" / "09-evaluation").glob("*.md")):
        if doc.name in NOT_FIGURES:
            continue
        named = MARK.findall(doc.read_text(encoding="utf-8"))
        if not named:  # every measurement doc publishes figures, whatever its headings say
            problems.append(f"{doc.relative_to(ROOT)}: publishes figures with no reproduce line")
        problems += [f"{doc.relative_to(ROOT)}: unknown figure {n!r}" for n in named if n not in FIGURES]
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    problems += [
        f"README.md: no row for {fid}"
        for fid, fig in FIGURES.items()
        if fig.doc and not re.search(rf"`python scripts/reproduce\.py {fid}[` ]", readme)
    ]
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("figure", nargs="?", choices=sorted(FIGURES))
    parser.add_argument("--list", action="store_true", help="List the figures ($0).")
    parser.add_argument("--check", action="store_true", help="Check the registry ($0).")
    parser.add_argument("--run", action="store_true", help="Run the steps (paid steps need spend).")
    parser.add_argument("--manifest", type=Path, help="The private manifest (ikys-* and real-repo).")
    args = parser.parse_args(argv)

    if args.check:
        problems = check()
        for p in problems:
            print(f"- {p}")
        print("REPRODUCIBLE" if not problems else f"{len(problems)} problem(s)")
        return 1 if problems else 0
    if args.list or not args.figure:
        for fid, fig in FIGURES.items():
            print(f"{fid:18} {fig.cost:>7}  {fig.doc or '(report pending)'}\n{'':27}{fig.what}")
        return 0

    fig = FIGURES[args.figure]
    # Printing only: placeholders may stay; running needs every value.
    steps = [resolve(s, args.manifest) for s in fig.steps] if args.run or args.manifest else fig.steps
    print(f"# {args.figure}: {fig.what}\n# doc: {fig.doc or 'pending'} · cost {fig.cost}")
    for need in fig.needs:
        print(f"# needs: {need}")
    for step in steps:
        print(" ".join(step))
    if not args.run:
        return 0
    for step in steps:
        print(f"\n$ {' '.join(step)}", flush=True)
        code = subprocess.run([sys.executable, *step[1:]], cwd=ROOT, check=False).returncode
        if code:
            print(f"stopped: exit {code}", file=sys.stderr)
            return code
    return 0


if __name__ == "__main__":
    sys.exit(main())
