"""Continuous validation on a pull request (M7-T3): what a PR changes in a target's
contract, settings or schema, which existing scenarios that reaches, and how those
scenarios fare on the PR's head. Run by the `action.yml` composite (M8-T11), on GitHub
or in any CI, or by hand; `scripts/pr_impact.py` is the same entry point.

    ecvt pr prepare --config ecvt.yaml --scenarios S --base <sha> --title-file T --body-file B
    ecvt pr prepare --target <folder> --scenarios S --base <sha> ...   # without an ecvt.yaml
    ecvt pr delta --out runs/pr --cache .ecvt-delta      # label / setting only
    ecvt pr finish --out runs/pr                          # after the replays
    ecvt pr summary --run runs/main                       # scheduled run on main

Paths are relative to the repository (`--repo`, default: the working directory).

`prepare` diffs the target's contract, settings and schema at the base commit against
the working tree into a change folder (`<out>/change/`). With `--config`, `ecvt.yaml`
names them (the repo source's `contract` and first `config` file, the db source's first
`schema_files`); with `--target`, they are the folder's `openapi.json`, `config.yaml`
and `schema.sql`. It then maps the impact
and writes the scenarios to replay (`rerun.jsonl`: the `rerun` ones — `invalidated`
ones are listed for rewriting, not replayed). The walk is the default and costs $0;
`--model` (label `impact:model`) adds the model's link and classify calls, under
`--max-usd`. The PR's title and body are the change document: outside text, fenced
for the model as every change document is (ADR 0030).

`delta` (label `impact:delta`, or the `ECVT_PR_DELTA` repository variable) asks a03 for
new cases. It is keyed by a hash of the typed diff (`delta_hash` in `state.json`): a
cached `<cache>/<hash>.jsonl` is reused, so pushing commits that leave the contract
alone generates nothing new.

`finish` diffs the replays on the base (`<out>/before/`) and the head (`<out>/replay/`)
with a07 (`regression.json`), so a scenario that already failed on the base is not
mistaken for one the PR broke. The folder is then a whole change flow, which a09
(`ecvt knowledge`) can learn from.

Everything lands in `<out>/comment.md` (one comment per PR, marked
`<!-- ecvt-impact -->`) and `<out>/state.json`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import yaml

from ecvt.untrusted import md_code, md_text

REPO_ROOT = Path.cwd()  # `--repo`: the repository the PR is on

MARKER = "<!-- ecvt-impact -->"
SIDES = (("contract", "openapi.json"), ("config", "config.yaml"), ("schema", "schema.sql"))  # without --config
KIND = {"contract": "api", "config": "config", "schema": "schema"}
SHOWN = 12  # scenarios listed per class in the comment


def _git_show(base: str, path: str) -> bytes | None:
    done = subprocess.run(["git", "show", f"{base}:{path}"], cwd=REPO_ROOT, capture_output=True, check=False)
    return done.stdout if done.returncode == 0 else None


def layout(config: str | None, target: str | None) -> tuple[str, tuple[tuple[str, str], ...]]:
    """The target folder (relative to the repository) and its watched files, by side.
    With `ecvt.yaml`: the repo source's folder, `contract`, first `config` file and the
    db source's first schema file, each inside that folder."""
    if not config:
        if not target:
            raise ValueError("give --config (an ecvt.yaml) or --target (a folder)")
        return target, SIDES
    from ecvt import sources

    project = sources.load(REPO_ROOT / config)
    repos = project.of_type("repo")
    if not repos:
        raise ValueError(f"{config}: no repo source names the target")
    folder = project.path(repos[0]).resolve()
    try:
        rel = folder.relative_to(REPO_ROOT.resolve()).as_posix() or "."
    except ValueError:
        raise ValueError(f"{config}: the repo source is outside the repository") from None
    sides = [("contract", repos[0].contract or "openapi.json")]
    if repos[0].config:
        sides.append(("config", repos[0].config[0]))
    for db in project.of_type("db"):
        for schema in project.schema_files(db)[:1]:
            try:
                sides.append(("schema", schema.resolve().relative_to(folder).as_posix()))
            except ValueError:
                raise ValueError(f"{config}: schema file {schema.name} is outside {rel}") from None
    return rel, tuple(sides)


def _contract(state: dict[str, Any]) -> str:
    return dict(state.get("sides") or SIDES).get("contract", "openapi.json")


def change_folder(base: str, target: str, title: str, body: str, out: Path, *, document_only: bool = False,
                  sides: tuple[tuple[str, str], ...] = SIDES) -> Path | None:  # fmt: skip
    """A change folder for what the PR changes in the target, or None when it changes
    none of its contract, settings or schema (and `document_only` is off)."""
    folder = out / "change"
    data: dict[str, Any] = {"id": "pr", "title": title or "pull request",
                            "document": (title + "\n\n" + body).strip() + "\n"}  # fmt: skip
    for side, name in sides:
        after = REPO_ROOT / target / name
        before = _git_show(base, name if target == "." else f"{target}/{name}")
        if before is None or not after.is_file() or before == after.read_bytes():
            continue
        (folder / "before" / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / "before" / name).write_bytes(before)
        data[side] = {"before": f"before/{name}", "after": str(after)}
        data.setdefault("kind", KIND[side])
    if "kind" not in data:
        if not document_only:
            return None
        data["kind"] = "business_rule"  # only the PR text: the model links it, or nothing is reached
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "change.yaml").write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return folder


def delta_hash(record: Any) -> str:
    items = [i.model_dump(mode="json", exclude={"rationale", "quote"}) for i in record.items]
    return hashlib.sha256(json.dumps(items, sort_keys=True).encode()).hexdigest()[:16]


def _state(out: Path) -> dict[str, Any]:
    path = out / "state.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _save(out: Path, state: dict[str, Any]) -> None:
    (out / "state.json").write_text(json.dumps(state, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def prepare(args: argparse.Namespace) -> int:
    from ecvt.adapters import graph_before
    from ecvt.changes import ingest_change
    from ecvt.impact import map_impact
    from ecvt.schema import read_scenarios_jsonl

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    body = Path(args.body_file).read_text(encoding="utf-8") if args.body_file else ""
    title = Path(args.title_file).read_text(encoding="utf-8").strip() if args.title_file else args.title
    target, sides = layout(args.config, args.target)
    folder = change_folder(args.base, target, title, body, out, document_only=args.model and bool(body), sides=sides)
    state: dict[str, Any] = {"target": target, "sides": [list(s) for s in sides], "scenarios": args.scenarios,
                             "model": args.model, "max_usd": args.max_usd, "spent_usd": 0.0}  # fmt: skip
    if folder is None:
        state["changed"] = False
        _save(out, state)
        (out / "comment.md").write_text(render(state, None, None), encoding="utf-8")
        print("no change to the target's contract, settings or schema")
        return 0
    record = ingest_change(folder, root=REPO_ROOT)
    scenarios = read_scenarios_jsonl(REPO_ROOT / args.scenarios)
    graph = graph_before(record, spec=REPO_ROOT / target / _contract(state),
                         scenarios=REPO_ROOT / args.scenarios, root=REPO_ROOT)  # fmt: skip
    impact = map_impact(record, graph, scenarios, change_file=folder / "change.yaml", use_model=args.model,
                        selection=args.selection)  # fmt: skip
    if args.knowledge and Path(args.knowledge).is_file():
        from agents.a09_knowledge.agent import Knowledge, hint_impact
        from ecvt.graph import (
            SCHEMA_VERSION as GRAPH_SCHEMA,  # a file learned on another graph is refused
        )

        impact = hint_impact(impact, record, scenarios, Knowledge.read(args.knowledge, graph_schema=GRAPH_SCHEMA),
                             source=args.knowledge)  # fmt: skip
    impact.write(out / "impact.json")
    record.write(out / "change.json")
    rerun = set(impact.ids("rerun"))
    (out / "rerun.jsonl").write_text("".join(s.model_dump_json(exclude_none=True) + "\n"
                                             for s in scenarios if s.id in rerun), encoding="utf-8")  # fmt: skip
    state.update(changed=True, kind=record.kind, diffed=record.diffed, items=len(record.items),
                 counts=impact.counts(), rerun=sorted(rerun), delta_hash=delta_hash(record),
                 spent_usd=round(float((impact.usage or {}).get("cost_usd") or 0.0), 6),
                 unreached=impact.unreached, model_error=impact.model_error)  # fmt: skip
    _save(out, state)
    (out / "comment.md").write_text(render(state, impact, None), encoding="utf-8")
    print(f"{out}: {impact.counts()}; replay {len(rerun)}; delta key {state['delta_hash']}")
    return 0


def delta(args: argparse.Namespace) -> int:
    from agents.a03_scenario_generator.delta import generate_delta
    from ecvt.changes import ChangeRecord
    from ecvt.impact import ImpactRecord
    from ecvt.llm import StructuredCallError
    from ecvt.schema import read_scenarios_jsonl, write_scenarios_jsonl

    out, cache = Path(args.out), Path(args.cache)
    state = _state(out)
    if not state.get("changed") or not state.get("delta_hash"):
        print("no change, no delta")
        return 0
    cached = cache / f"{state['delta_hash']}.jsonl"
    if cached.is_file():
        (out / "delta.jsonl").write_bytes(cached.read_bytes())
        state["delta"] = {"from": "cache", "count": sum(1 for line in cached.read_text().splitlines() if line.strip())}
    elif state["spent_usd"] >= state["max_usd"]:
        state["delta"] = {"from": "skipped", "reason": f"the ${state['max_usd']} cap is spent"}
    else:
        record = ChangeRecord.model_validate_json((out / "change.json").read_text(encoding="utf-8"))
        impact = ImpactRecord.model_validate_json((out / "impact.json").read_text(encoding="utf-8"))
        from agents.a01_manager.change_router import _focus_candidates

        try:
            made, result = generate_delta(spec_path=REPO_ROOT / state["target"] / _contract(state),
                                          target=state["target"], record=record, impact=impact,
                                          existing=read_scenarios_jsonl(REPO_ROOT / (args.scenarios or state["scenarios"])),
                                          focus=_focus_candidates(record, impact), count=args.count)  # fmt: skip
        except StructuredCallError as exc:
            state["spent_usd"] = round(state["spent_usd"] + float(exc.usage.as_dict().get("cost_usd") or 0), 6)
            state["delta"] = {"from": "failed", "reason": exc.explain("generate_delta")[:300]}
        else:
            cache.mkdir(parents=True, exist_ok=True)
            write_scenarios_jsonl(cached, made)
            (out / "delta.jsonl").write_bytes(cached.read_bytes())
            state["spent_usd"] = round(state["spent_usd"] + float(result.usage.as_dict().get("cost_usd") or 0), 6)
            state["delta"] = {"from": "generated", "count": len(made.scenarios)}
    _save(out, state)
    print(f"delta: {state['delta']}")
    return 0


def _verdicts(run_dir: Path) -> dict[str, str]:
    from ecvt.scoring import read_scores_jsonl

    path = run_dir / "scores.jsonl"
    return {s.scenario_id: s.verdict.value if hasattr(s.verdict, "value") else str(s.verdict)
            for s in read_scores_jsonl(path)} if path.is_file() else {}  # fmt: skip


ORDER = ("newly_failing", "verdict_changed", "observation_changed", "newly_passing", "unchanged",
         "only_before", "only_after")  # how a07's classes are listed: what needs a look first


def unreached(elements: list[str], model: bool) -> str:
    """Changed elements no scenario reaches, each group with why: a setting or rule is
    tied to no operation until the model links it; an operation or a field simply has
    no existing scenario on it, so only new cases (the delta) can cover it."""
    unlinked = [u for u in elements if u.startswith(("config_key:", "rule:"))]
    untested = [u for u in elements if u not in unlinked]
    parts = []
    if untested:
        parts.append(", ".join(md_code(u) for u in untested) + " — no existing scenario calls it; "
                     "new cases (label `impact:delta`) can")
    if unlinked:
        parts.append(", ".join(md_code(u) for u in unlinked)
                     + ("" if model else " — a setting or rule names no operation until the model links it"))
    return " · ".join(parts)


def render(state: dict[str, Any], impact: Any, replays: dict[str, dict[str, str]] | None,
           classes: dict[str, str] | None = None) -> str:  # fmt: skip
    """The PR comment, in Markdown. No PR text is echoed back. With `classes` (a07's
    diff of the base and head replays) a verdict reads `before → after`, and what
    newly fails leads.

    M8-T6 (ADR 0052): everything ECVT did not write itself — element names from the
    PR's contract, ids, model reasons, error messages — goes through `md_code` or
    `md_text`, so the PR's author cannot make the bot's comment carry HTML, a mention,
    a link or a block of their own."""
    lines = [MARKER, f"### ECVT change impact — {md_code(state.get('target', 'target'))}", ""]
    if not state.get("changed"):
        lines += ["This PR changes none of the target's contract, settings or schema; no scenario is selected.",
                  "", _footer(state)]  # fmt: skip
        return "\n".join(lines) + "\n"
    mode = "rules + model" if state.get("model") else "rules + walk, no model"
    cost = f"${state['spent_usd']:.4f} of the ${state['max_usd']} cap" if state.get("model") else "$0"
    changed = ", ".join(md_code(d) for d in state["diffed"]) or "the PR text only"
    lines += [f"**Changed:** {changed} — {state['items']} typed item(s) · **mode:** {mode} · **cost:** {cost}", ""]
    counts = state["counts"]
    lines += ["| invalidated | rerun | ambiguous | untouched |", "|---|---|---|---|",
              f"| {counts['invalidated']} | {counts['rerun']} | {counts['ambiguous']} | {counts['untouched']} |", ""]  # fmt: skip
    if state.get("unreached"):
        lines += [f"**Reached by no scenario:** {unreached(state['unreached'], bool(state.get('model')))}", ""]
    classes = classes or {}
    newly = sorted(s for s, c in classes.items() if c == "newly_failing")
    if newly:
        lines += [f"> **{len(newly)} newly failing on this PR** (they pass on the base): "
                  + ", ".join(md_code(s) for s in newly), ""]  # fmt: skip
    if state.get("model_error"):
        lines += [f"> The model's classification failed; the walk's answer stands ({md_text(state['model_error'], 160)}).", ""]
    by_id = {s.id: s for s in impact.scenarios} if impact is not None else {}
    after = (replays or {}).get("after", {})
    before = (replays or {}).get("before", {})
    rank = {c: i for i, c in enumerate(ORDER)}
    for label, intro in (("invalidated", "**Invalidated** — rewrite before trusting them:"),
                         ("rerun", "**Re-run on this PR's head:**"), ("ambiguous", "**Ambiguous** — a person decides:")):
        ids = sorted((s for s, e in by_id.items() if e.label == label),
                     key=lambda s: (rank.get(classes.get(s, ""), len(ORDER)), s))  # fmt: skip
        if not ids:
            continue
        # One reason shared by several scenarios (the walk's, typically) is said once.
        why = Counter((by_id[s].decided_by, by_id[s].reason) for s in ids).most_common(1)[0]
        common = why[0] if why[1] > 1 else None
        if common:
            intro += f" ({why[1]} of {len(ids)}: {md_text(common[0], 40)} — {md_text(common[1])})"
        lines.append(intro)
        for sid in ids[:SHOWN]:
            verdict = f" — **{after[sid]}**" if sid in after else ""
            if sid in classes:
                verdict = f" — {before.get(sid, '–')} → **{after.get(sid, '–')}**, {classes[sid].replace('_', ' ')}"
            own = (by_id[sid].decided_by, by_id[sid].reason)
            lines.append(f"- {md_code(sid)}{verdict}" + ("" if own == common else f" · {md_text(own[0], 40)}: {md_text(own[1])}"))
        if len(ids) > SHOWN:
            lines.append(f"- … and {len(ids) - SHOWN} more (artifact `impact.json`)")
        lines.append("")
    if classes:
        tally = ", ".join(f"{sum(1 for c in classes.values() if c == k)} {k.replace('_', ' ')}"
                          for k in ORDER if k in classes.values())  # fmt: skip
        already = sum(1 for s, c in classes.items() if c == "unchanged" and after.get(s) != "pass")
        lines += [f"**Replay, base → head:** {tally}" + (f" ({already} of them not passing on the base either)"
                                                          if already else ""), ""]  # fmt: skip
    elif after:
        tally = {v: sum(1 for x in after.values() if x == v) for v in sorted(set(after.values()))}
        lines += ["**Replay:** " + ", ".join(f"{n} {v}" for v, n in tally.items()), ""]
    d = state.get("delta")
    if d:
        new = (replays or {}).get("delta", {})
        tally = ", ".join(f"{sum(1 for x in new.values() if x == v)} {v}" for v in sorted(set(new.values())))
        reason = f" — {md_text(d['reason'])}" if d.get("reason") else ""
        ran = f"; on the head: {tally}" if tally else ""
        lines += [f"**New cases (a03 delta):** {d.get('count', 0)} ({md_text(d['from'], 60)}){reason}{ran}", ""]
    lines.append(_footer(state))
    return "\n".join(lines) + "\n"


def _footer(state: dict[str, Any]) -> str:
    hint = "" if state.get("model") else " Label `impact:model` to let the model read the PR text (budget-capped)."
    return f"<sub>ECVT M7-T3 · walk by default.{hint} Artifacts: `impact.json`, `state.json`.</sub>"


def finish(args: argparse.Namespace) -> int:
    from ecvt.impact import ImpactRecord

    out = Path(args.out)
    state = _state(out)
    impact = None
    if (out / "impact.json").is_file():
        impact = ImpactRecord.model_validate_json((out / "impact.json").read_text(encoding="utf-8"))
    replays = {"before": _verdicts(out / "before"), "after": _verdicts(out / "replay"),
               "delta": _verdicts(out / "delta-replay")}  # fmt: skip
    classes: dict[str, str] = {}
    if replays["before"] and replays["after"]:  # a07's diff: what this PR changed, not what was already failing
        from agents.a07_regression.agent import diff_runs

        report = diff_runs(out / "before", out / "replay", change="pr",
                           impact=impact.model_dump(mode="json") if impact is not None else None)  # fmt: skip
        report.write(out / "regression.json")
        classes = {d.id: d.change for d in report.scenarios}
        state["alarm"] = report.alarm
    state["replay"] = replays["after"]
    _save(out, state)
    (out / "comment.md").write_text(render(state, impact, replays, classes), encoding="utf-8")
    print((out / "comment.md").read_text(encoding="utf-8"))
    return 0


def summary(args: argparse.Namespace) -> int:
    """The scheduled run on main: the whole frozen set's verdicts, as Markdown."""
    verdicts = _verdicts(Path(args.run))
    if not verdicts:
        print(f"no scores in {args.run}", file=sys.stderr)
        return 1
    failing = sorted(s for s, v in verdicts.items() if v != "pass")
    tally = ", ".join(f"{sum(1 for v in verdicts.values() if v == x)} {x}" for x in sorted(set(verdicts.values())))
    print(f"### ECVT on main — {md_code(args.target)}\n\n{len(verdicts)} scenarios: {tally}.\n")
    if failing:
        print("Not passing: " + ", ".join(f"{md_code(s)} ({md_text(verdicts[s], 20)})" for s in failing) + "\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ecvt pr", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    parser.add_argument("--repo", help="The repository the PR is on (default: the working directory).")
    p = sub.add_parser("prepare")
    p.add_argument("--base", required=True, help="The PR's base commit.")
    p.add_argument("--title", default="")
    p.add_argument("--title-file", help="The PR title, as a file (CI: never on the command line).")
    p.add_argument("--body-file", help="The PR body, as a file (never on the command line).")
    where = p.add_mutually_exclusive_group(required=True)
    where.add_argument("--config", help="The project's ecvt.yaml: it names the target's files (ADR 0045).")
    where.add_argument("--target", help="The target folder: its openapi.json, config.yaml and schema.sql.")
    p.add_argument("--scenarios", required=True, help="The scenario set to select from.")
    p.add_argument("--model", action="store_true", help="Label impact:model: link and classify calls.")
    p.add_argument("--selection", choices=("model", "hybrid"), default="model",
                   help="With --model: hybrid lets the model only filter the walk's candidates (M7-T1b).")
    p.add_argument("--knowledge", help="a09's knowledge.json, when there is one.")
    p.add_argument("--max-usd", type=float, default=0.25, help="Budget cap of one run.")
    p.add_argument("--out", default="runs/pr")
    d = sub.add_parser("delta")
    d.add_argument("--out", default="runs/pr")
    d.add_argument("--cache", default=".ecvt-delta")
    d.add_argument("--scenarios", help="Default: the set prepare selected from.")
    d.add_argument("--count", type=int, default=6)
    f = sub.add_parser("finish")
    f.add_argument("--out", default="runs/pr")
    s = sub.add_parser("summary")
    s.add_argument("--run", required=True)
    s.add_argument("--target", default="target", help="A label for the heading.")
    args = parser.parse_args(argv)
    if args.repo:
        global REPO_ROOT
        REPO_ROOT = Path(args.repo).resolve()
    if args.cmd != "prepare":
        return {"delta": delta, "finish": finish, "summary": summary}[args.cmd](args)
    from ecvt import (
        budget,  # M8-T10: reached, the model is off and the walk's comment still goes out
    )

    with budget.session(run_max_usd=args.max_usd):
        try:
            return prepare(args)
        except (ValueError, OSError) as exc:  # ecvt.yaml / layout problems: say which, no traceback
            print(f"ecvt pr prepare: {exc}", file=sys.stderr)
            return 2


if __name__ == "__main__":
    sys.exit(main())
