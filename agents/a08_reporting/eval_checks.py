"""python-check scorers for a08's eval set. The facts and the layout are code, so
these cases are graded by code against the case's `expected` block, which the
adapter never passes on (and which no model call sees)."""

from __future__ import annotations

from typing import Any

from ecvt.evals import EvalCase, Invocation


def matches_expected(case: EvalCase, inv: Invocation) -> tuple[bool, str]:
    """Selection lists, elements, equal facts across languages, and text in reports."""
    want = case.input.get("expected") or {}
    if "error" in want:
        ok = bool(inv.error) and want["error"] in inv.error
        return ok, f"error {inv.error!r}" + ("" if ok else f", wanted {want['error']!r}")
    out: dict[str, Any] = inv.obj or {}
    if not out:
        return False, f"no report (error: {inv.error})"
    facts = out["report"]["facts"]
    problems = []
    for key in ("update", "rerun", "ask", "new", "missed"):
        if key in want and [s["id"] for s in facts[key]] != want[key]:
            problems.append(f"{key} {[s['id'] for s in facts[key]]} != {want[key]}")
    if "elements" in want and [e["id"] for e in facts["elements"]] != want["elements"]:
        problems.append(f"elements {[e['id'] for e in facts['elements']]} != {want['elements']}")
    if "unreached" in want and facts["unreached"] != want["unreached"]:
        problems.append(f"unreached {facts['unreached']} != {want['unreached']}")
    if want.get("facts_equal") and not out.get("facts_equal"):
        problems.append("facts differ between languages")
    for name, needles in (want.get("contains") or {}).items():
        text = out["texts"][name]
        problems += [f"{name} lacks {n!r}" for n in needles if n not in text]
    for name, needles in (want.get("lacks") or {}).items():
        text = out["texts"][name]
        problems += [f"{name} holds {n!r}" for n in needles if n in text]
    if "calls" in want and ((out["report"].get("usage") or {}).get("calls") or 0) != want["calls"]:
        problems.append(f"model calls != {want['calls']}")
    return (not problems, "; ".join(problems) or "as expected")
