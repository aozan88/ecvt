"""python-check scorers for a07's eval set: the diff is code, so its cases are graded
by code against the case's `expected` block (which the adapter never passes on)."""

from __future__ import annotations

from typing import Any

from ecvt.evals import EvalCase, Invocation


def matches_expected(case: EvalCase, inv: Invocation) -> tuple[bool, str]:
    """Each scenario's class, the alarm, and — where given — counts, agreement and
    racy flags equal what the case expects."""
    report: dict[str, Any] = inv.obj or {}
    if not report:
        return False, f"no report (error: {inv.error})"
    want = case.input.get("expected") or {}
    got_classes = {s["id"]: s["change"] for s in report.get("scenarios", [])}
    problems = []
    if "classes" in want and got_classes != want["classes"]:
        problems.append(f"classes {got_classes} != {want['classes']}")
    for key in ("alarm", "counts", "agreement"):
        if key in want and report.get(key) != want[key]:
            problems.append(f"{key} {report.get(key)} != {want[key]}")
    if "racy" in want:
        racy = sorted(s["id"] for s in report.get("scenarios", []) if s.get("racy"))
        if racy != sorted(want["racy"]):
            problems.append(f"racy {racy} != {sorted(want['racy'])}")
    if "calls" in want and ((report.get("usage") or {}).get("calls") or 0) != want["calls"]:
        problems.append(
            f"model calls {(report.get('usage') or {}).get('calls') or 0} != {want['calls']}"
        )
    return (not problems, "; ".join(problems) or "as expected")
