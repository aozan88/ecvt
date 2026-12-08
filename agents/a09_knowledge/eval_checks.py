"""python-check scorer for a09's eval set: hints are code, so each case is graded by
code against its `expected` block (which the adapter never passes on)."""

from __future__ import annotations

from typing import Any

from ecvt.evals import EvalCase, Invocation


def matches_expected(case: EvalCase, inv: Invocation) -> tuple[bool, str]:
    """Labels and deciders of the scenarios the case names, the number of hints, the
    change left out, and quotes kept as the model gave them."""
    got: dict[str, Any] = inv.obj or {}
    if not got:
        return False, f"no answer (error: {inv.error})"
    want = case.input.get("expected") or {}
    problems = []
    for key in ("labels", "decided_by"):
        for sid, value in (want.get(key) or {}).items():
            if got[key].get(sid) != value:
                problems.append(f"{key}[{sid}] {got[key].get(sid)!r} != {value!r}")
    if "hints" in want and len(got["hints"]) != want["hints"]:
        problems.append(f"hints {len(got['hints'])} != {want['hints']}")
    if "excluded" in want and got["knowledge"]["excluded"] != want["excluded"]:
        problems.append(f"excluded {got['knowledge']['excluded']} != {want['excluded']}")
    given = {s["id"]: s.get("quote") for s in case.input["current"]["scenarios"]}
    changed = [sid for sid, q in given.items() if got["quotes"].get(sid) != q]
    if changed:
        problems.append(f"quotes changed for {changed}")
    return (not problems, "; ".join(problems) or "as expected")
