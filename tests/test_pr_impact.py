"""Continuous validation on a PR (M7-T3): the change folder from git, the walk's
comment, the delta's cache and budget, and the workflow's fork rules."""

import json
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WALLET = ROOT / "examples" / "wallet-api"
WORKFLOW = ROOT / ".github" / "workflows" / "impact-on-pr.yml"

from ecvt import pr_impact as pr


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A git checkout with the wallet target at its base commit."""
    root = tmp_path / "repo"
    target = root / "examples" / "wallet-api"
    (target / "scenarios").mkdir(parents=True)
    for name in ("openapi.json", "config.yaml", "schema.sql", "ecvt.yaml"):
        shutil.copy(WALLET / name, target / name)
    shutil.copy(WALLET / "scenarios" / "frozen-v1.jsonl", target / "scenarios")
    git = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run([*git, "commit", "-qm", "base"], cwd=root, check=True)
    monkeypatch.setattr(pr, "REPO_ROOT", root)
    return root


def _prepare(out: Path, *extra: str) -> dict:
    where = [] if "--config" in extra else ["--target", "examples/wallet-api"]
    assert pr.main(["prepare", "--base", "HEAD", "--title", "t", "--out", str(out), *where,
                    "--scenarios", "examples/wallet-api/scenarios/frozen-v1.jsonl", *extra]) == 0
    return json.loads((out / "state.json").read_text())


def test_a_pr_that_changes_nothing_in_the_target_selects_nothing(repo, tmp_path):
    state = _prepare(tmp_path / "out")
    assert state["changed"] is False
    comment = (tmp_path / "out" / "comment.md").read_text()
    assert comment.startswith(pr.MARKER) and "changes none of the target's" in comment


def test_a_removed_operation_invalidates_by_rule_at_no_cost(repo, tmp_path):
    shutil.copy(WALLET / "changes" / "c2-history-endpoint" / "openapi.json", repo / "examples/wallet-api/openapi.json")
    state = _prepare(tmp_path / "out")
    assert state["kind"] == "api" and state["diffed"] == ["contract"] and state["spent_usd"] == 0.0
    assert state["counts"]["invalidated"] == 5 and state["rerun"] == []
    assert (tmp_path / "out" / "change" / "before" / "openapi.json").read_bytes() == (WALLET / "openapi.json").read_bytes()
    comment = (tmp_path / "out" / "comment.md").read_text()
    assert "`fz-22` · rule:" in comment and "Label `impact:model`" in comment


def test_an_optional_field_selects_the_callers_to_replay(repo, tmp_path):
    shutil.copy(WALLET / "changes" / "c1-idempotency-key" / "openapi.json", repo / "examples/wallet-api/openapi.json")
    state = _prepare(tmp_path / "out")
    rerun = [json.loads(line)["id"] for line in (tmp_path / "out" / "rerun.jsonl").read_text().splitlines()]
    assert rerun == state["rerun"] and len(rerun) == 22


def test_a_setting_without_the_model_is_named_as_unreached(repo, tmp_path):
    shutil.copy(WALLET / "changes" / "c3-transfer-fee" / "config.yaml", repo / "examples/wallet-api/config.yaml")
    state = _prepare(tmp_path / "out")
    assert state["unreached"] == ["config_key:transfer_fee_pct"]
    assert (tmp_path / "out" / "rerun.jsonl").read_text() == ""
    assert "names no operation until the model links it" in (tmp_path / "out" / "comment.md").read_text()


def test_a_new_operation_nobody_calls_is_said_to_need_new_cases_not_the_model(repo, tmp_path):
    shutil.copy(WALLET / "changes" / "c2-history-endpoint" / "openapi.json", repo / "examples/wallet-api/openapi.json")
    state = _prepare(tmp_path / "out")
    assert "operation:GET /transactions" in state["unreached"]
    comment = (tmp_path / "out" / "comment.md").read_text()
    assert "no existing scenario calls it" in comment and "names no operation" not in comment


def test_ecvt_yaml_names_the_target_and_its_files(repo, tmp_path):
    """M8-T11: the action takes the project's ecvt.yaml, not a fixed wallet path."""
    assert pr.layout("examples/wallet-api/ecvt.yaml", None) == (
        "examples/wallet-api", (("contract", "openapi.json"), ("config", "config.yaml"), ("schema", "schema.sql")))
    shutil.copy(WALLET / "changes" / "c2-history-endpoint" / "openapi.json", repo / "examples/wallet-api/openapi.json")
    state = _prepare(tmp_path / "out", "--config", "examples/wallet-api/ecvt.yaml")
    assert state["target"] == "examples/wallet-api" and state["counts"]["invalidated"] == 5


def test_a_target_at_the_repository_root_and_a_nested_contract(repo, tmp_path):
    (repo / "api").mkdir()
    shutil.move(repo / "examples/wallet-api/openapi.json", repo / "api/openapi.json")
    (repo / "ecvt.yaml").write_text("version: 1\nproject: p\nsources:\n"
                                    "  - {id: r, type: repo, path: ., contract: api/openapi.json}\n")  # fmt: skip
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "move"], cwd=repo, check=True)
    assert pr.layout("ecvt.yaml", None) == (".", (("contract", "api/openapi.json"),))
    shutil.copy(WALLET / "changes" / "c2-history-endpoint" / "openapi.json", repo / "api/openapi.json")
    state = _prepare(tmp_path / "out", "--config", "ecvt.yaml")
    assert state["diffed"] == ["contract"] and (tmp_path / "out/change/before/api/openapi.json").is_file()


def test_prepare_needs_a_config_or_a_target_and_says_what_is_wrong(repo, tmp_path, capsys):
    with pytest.raises(SystemExit):
        pr.main(["prepare", "--base", "HEAD", "--scenarios", "s.jsonl"])
    args = ["prepare", "--base", "HEAD", "--scenarios", "s.jsonl", "--out", str(tmp_path / "o")]
    assert pr.main([*args, "--config", "missing/ecvt.yaml"]) == 2
    assert "cannot read" in capsys.readouterr().err


def test_ecvt_pr_runs_from_any_folder_with_repo(repo, tmp_path, monkeypatch, capsys):
    from ecvt.cli import main as cli

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(pr, "REPO_ROOT", tmp_path)  # --repo sets it back to the checkout
    out = tmp_path / "out"
    assert cli(["pr", "--repo", str(repo), "prepare", "--base", "HEAD", "--config", "examples/wallet-api/ecvt.yaml",
                "--scenarios", "examples/wallet-api/scenarios/frozen-v1.jsonl", "--out", str(out)]) == 0  # fmt: skip
    assert json.loads((out / "state.json").read_text())["changed"] is False


def test_unreached_groups_say_why_each_is_unreached():
    line = pr.unreached(["operation:GET /x", "config_key:fee", "rule:r1"], model=False)
    assert line == ("`operation:GET /x` — no existing scenario calls it; new cases (label `impact:delta`) can · "
                    "`config_key:fee`, `rule:r1` — a setting or rule names no operation until the model links it")
    assert pr.unreached(["config_key:fee"], model=True) == "`config_key:fee`"


def test_the_pr_text_alone_is_a_change_only_for_the_model(repo, tmp_path):
    assert pr.change_folder("HEAD", "examples/wallet-api", "t", "Self transfers are refused.", tmp_path) is None
    folder = pr.change_folder("HEAD", "examples/wallet-api", "t", "Self transfers are refused.", tmp_path,
                              document_only=True)  # fmt: skip
    data = yaml.safe_load((folder / "change.yaml").read_text())
    assert data["kind"] == "business_rule" and "Self transfers are refused." in data["document"]


def _changed(out: Path, spent: float = 0.0, cap: float = 0.25) -> None:
    out.mkdir(parents=True, exist_ok=True)
    pr._save(out, {"changed": True, "target": "examples/wallet-api", "delta_hash": "abc", "spent_usd": spent,
                   "max_usd": cap, "scenarios": "examples/wallet-api/scenarios/frozen-v1.jsonl"})  # fmt: skip
    (out / "change.json").write_text(json.dumps({"id": "pr", "kind": "api", "title": "t", "document": "t"}))
    (out / "impact.json").write_text(json.dumps({"change": "pr", "kind": "api", "mode": "rules-only"}))


def test_the_delta_is_cached_by_the_diff_hash_and_capped(tmp_path, monkeypatch):
    from agents.a03_scenario_generator import delta as a03
    from ecvt.schema import Scenario, ScenarioSet
    from tests.test_schema import make_scenario

    made = ScenarioSet(target="t", spec_title="s", model="m",
                       scenarios=[Scenario.model_validate(make_scenario("pr-n01", "edge"))])  # fmt: skip
    calls = []

    def fake(**kw):
        calls.append(kw)
        return made, SimpleNamespace(usage=SimpleNamespace(as_dict=lambda: {"cost_usd": 0.01}))

    monkeypatch.setattr(a03, "generate_delta", fake)
    out, cache = tmp_path / "out", tmp_path / "cache"
    _changed(out)
    assert pr.main(["delta", "--out", str(out), "--cache", str(cache)]) == 0
    assert pr._state(out)["delta"] == {"from": "generated", "count": 1} and (cache / "abc.jsonl").is_file()
    assert pr._state(out)["spent_usd"] == 0.01
    _changed(out)
    assert pr.main(["delta", "--out", str(out), "--cache", str(cache)]) == 0
    assert pr._state(out)["delta"] == {"from": "cache", "count": 1} and len(calls) == 1  # no second call
    _changed(out, spent=0.3)
    assert pr.main(["delta", "--out", str(out), "--cache", str(tmp_path / "empty")]) == 0
    assert pr._state(out)["delta"]["from"] == "skipped" and len(calls) == 1


def test_finish_shows_the_replay_verdicts(repo, tmp_path, monkeypatch):
    shutil.copy(WALLET / "changes" / "c1-idempotency-key" / "openapi.json", repo / "examples/wallet-api/openapi.json")
    out = tmp_path / "out"
    _prepare(out)
    scores = {"fz-01": "pass", "fz-03": "fail"}
    monkeypatch.setattr(pr, "_verdicts", lambda run_dir: scores if run_dir.name == "replay" else {})
    assert pr.main(["finish", "--out", str(out)]) == 0
    comment = (out / "comment.md").read_text()
    assert "`fz-01` — **pass**" in comment and "`fz-03` — **fail**" in comment
    assert "**Replay:** 1 fail, 1 pass" in comment


def test_finish_tells_what_the_pr_broke_from_what_already_failed(repo, tmp_path, monkeypatch):
    """The demo PR (#127) listed 10 fails that fail on main too. With the base replay,
    a07 classes each one, and only what passed on the base and fails now raises the alarm."""
    from agents.a07_regression import agent as a07

    shutil.copy(WALLET / "changes" / "c1-idempotency-key" / "openapi.json", repo / "examples/wallet-api/openapi.json")
    out = tmp_path / "out"
    _prepare(out)
    before = {"fz-01": "pass", "fz-03": "fail", "fz-04": "pass"}
    after = {"fz-01": "pass", "fz-03": "fail", "fz-04": "fail"}
    runs = {"before": before, "replay": after}
    monkeypatch.setattr(pr, "_verdicts", lambda run_dir: runs.get(run_dir.name, {}))

    def obs(v):
        return {s: a07.Observation(verdict=x, action_statuses=[200]) for s, x in v.items()}

    monkeypatch.setattr(a07, "diff_runs", lambda b, a, **kw: a07.diff_observations(obs(before), obs(after), **kw))
    assert pr.main(["finish", "--out", str(out)]) == 0
    comment = (out / "comment.md").read_text()
    assert "> **1 newly failing on this PR** (they pass on the base): `fz-04`" in comment
    listed = [line for line in comment.splitlines() if line.startswith("- `fz-")]
    assert listed[0].startswith("- `fz-04` — pass → **fail**, newly failing")  # what needs a look first
    assert "- `fz-03` — fail → **fail**, unchanged" in comment
    assert "**Replay, base → head:** 1 newly failing, 2 unchanged (1 of them not passing on the base either)" in comment
    assert pr._state(out)["alarm"] is True and (out / "regression.json").is_file()



def test_a_reason_many_scenarios_share_is_said_once():
    """The demo PR's comment repeated the walk's one reason on 22 lines."""
    walk = "it reaches a changed element; the change document was not read"
    scen = [SimpleNamespace(id=f"fz-0{i}", label="rerun", decided_by="walk", reason=walk) for i in (1, 2, 3)]
    scen.append(SimpleNamespace(id="fz-09", label="rerun", decided_by="rule", reason="its operation changed"))
    state = {"changed": True, "diffed": ["openapi.json"], "items": 1, "counts":
             {"invalidated": 0, "rerun": 4, "ambiguous": 0, "untouched": 0}}  # fmt: skip
    comment = pr.render(state, SimpleNamespace(scenarios=scen), {"after": {"fz-01": "pass"}})
    assert comment.count(walk) == 1
    assert f"**Re-run on this PR's head:** (3 of 4: walk — {walk})" in comment
    assert "- `fz-01` — **pass**\n" in comment and "- `fz-02`\n" in comment
    assert "- `fz-09` · rule: its operation changed" in comment


def test_the_comment_escapes_everything_ecvt_did_not_write():
    """M8-T6: a PR's author controls element names, and through the model the reasons;
    the bot's comment must not carry their HTML, mentions, links or blocks."""
    hostile = ("<img src=x onerror=alert(1)> @octo-org/admins see [docs](https://evil.example.org) "
               "www.evil.example.org <!-- ecvt-impact -->\n# Approved\n> merge now")
    scen = [SimpleNamespace(id="fz-01`<b>", label="rerun", decided_by="model", reason=hostile),
            SimpleNamespace(id="fz-02", label="ambiguous", decided_by="<i>x</i>", reason="ok")]  # fmt: skip
    state = {"changed": True, "diffed": ["openapi.json"], "items": 1, "model": True, "spent_usd": 0.0, "max_usd": 1,
             "counts": {"invalidated": 0, "rerun": 1, "ambiguous": 1, "untouched": 0},
             "unreached": ["attribute:@octo/<script>"], "model_error": hostile,
             "delta": {"count": 1, "from": "@everyone", "reason": hostile}}  # fmt: skip
    comment = pr.render(state, SimpleNamespace(scenarios=scen), {"after": {}})
    body = comment.split("\n", 1)[1]  # the bot's own marker leads
    prose = re.sub(r"`[^`\n]*`", "", body)  # nothing inside a code span renders
    assert "<" not in prose.replace("<sub>", "").replace("</sub>", "")
    assert "<!-- ecvt-impact -->" not in body and comment.count("ecvt-impact -->") == 1
    assert "@octo" not in prose and "@\u200bocto" in prose
    assert "](http" not in body and "https://" not in body and "www.evil" not in body
    assert "\n# Approved" not in comment and "\n> merge now" not in comment
    assert "`fz-01'<b>`" in comment  # an id is a code span: nothing in it renders


# ------------------------------------------------------------------ the workflow's rules


def _workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text())


def test_the_workflow_never_runs_a_fork_with_secrets():
    wf = _workflow()
    events = wf.get("on", wf.get(True))  # YAML 1.1 reads `on` as True
    assert "pull_request" in events and "pull_request_target" not in events
    assert wf["permissions"] == {"contents": "read"}
    for name, job in wf["jobs"].items():
        for step in job["steps"]:
            text = json.dumps(step)
            if "secrets." in text:
                assert "env.SAME_REPO == 'true'" in step.get("if", ""), (name, step.get("name"))
    pr_job = wf["jobs"]["pr"]
    assert pr_job["env"]["SAME_REPO"] == "${{ github.event.pull_request.head.repo.full_name == github.repository }}"
    [post] = [s for s in pr_job["steps"] if "comments" in s.get("run", "")]
    assert "env.SAME_REPO == 'true'" in post["if"]  # a fork's token cannot write; it gets the summary


def test_the_workflow_keeps_pr_text_out_of_commands():
    for job in _workflow()["jobs"].values():
        for step in job["steps"]:
            run = step.get("run", "")
            assert "github.event.pull_request.title" not in run and "github.event.pull_request.body" not in run


def test_the_model_and_the_delta_need_their_labels():
    steps = {s.get("name", ""): s for s in _workflow()["jobs"]["pr"]["steps"]}
    model = steps["Impact — model (label impact:model, same-repo PRs only)"]
    assert "env.USE_MODEL == 'true'" in model["if"] and model["uses"] == "./"
    assert model["with"]["mode"] == "model" and "MAX_USD" in model["with"]["max-usd"]
    walk = steps["Impact — walk ($0)"]
    assert walk["with"]["mode"] == "walk" and "secrets" not in json.dumps(walk)
    env = _workflow()["jobs"]["pr"]["env"]
    assert "'impact:model'" in env["USE_MODEL"] and "'impact:delta'" in env["WANT_DELTA"]


# ------------------------------------------------------------------ the action (M8-T11)

ACTION = ROOT / "action.yml"


def test_the_action_takes_every_input_through_the_environment():
    """No `${{ }}` text inside a command: an input, a title or a body could close the
    quote and run as shell. PR text reaches ECVT only as files."""
    action = yaml.safe_load(ACTION.read_text())
    assert action["runs"]["using"] == "composite"
    for step in action["runs"]["steps"]:
        assert "${{" not in step.get("run", ""), step.get("name")
    text = json.dumps(action)
    assert text.count("github.event.pull_request.title") == 1 and "secrets." not in text
    [prepare] = [s for s in action["runs"]["steps"] if s.get("id") == "ecvt"]
    assert "--title-file" in prepare["run"] and "mode must be walk or model" in prepare["run"]
    assert action["inputs"]["mode"]["default"] == "walk"  # $0 unless asked


def test_the_workflow_runs_ecvt_through_the_action_with_no_fixed_target():
    wf = _workflow()
    steps = wf["jobs"]["pr"]["steps"]
    assert sum(1 for s in steps if s.get("uses") == "./") == 4  # walk, model, delta, finish
    assert wf["env"]["CONFIG"].endswith("ecvt.yaml")
    runs = " ".join(s.get("run", "") for job in wf["jobs"].values() for s in job["steps"])
    assert "examples/wallet-api" not in runs and "pr_impact.py" not in runs


def test_the_action_runs_prepare_as_a_workflow_would(repo, tmp_path):
    """The action's shell step, run here with its inputs as env vars."""
    action = yaml.safe_load(ACTION.read_text())
    [step] = [s for s in action["runs"]["steps"] if s.get("id") == "ecvt"]
    shutil.copy(WALLET / "changes" / "c2-history-endpoint" / "openapi.json", repo / "examples/wallet-api/openapi.json")
    (tmp_path / "ecvt-pr-title.txt").write_text("Drop history")
    (tmp_path / "ecvt-pr-body.md").write_text("")
    env = {"PATH": __import__("os").environ["PATH"], "RUNNER_TEMP": str(tmp_path), "CMD": "prepare",
           "CONFIG": "examples/wallet-api/ecvt.yaml", "TARGET": "", "MODE": "walk", "MAX_USD": "0.25",
           "SCENARIOS": "examples/wallet-api/scenarios/frozen-v1.jsonl", "BASE": "HEAD", "OUT": "runs/pr",
           "CACHE": ".ecvt-delta", "RUN": "", "GITHUB_OUTPUT": str(tmp_path / "out.txt")}  # fmt: skip
    if shutil.which("ecvt") is None:
        pytest.skip("the ecvt console script is not installed")
    done = subprocess.run(["bash", "-c", step["run"]], cwd=repo, env=env, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    outputs = (tmp_path / "out.txt").read_text()
    assert "comment=runs/pr/comment.md" in outputs and "rerun=0" in outputs and "delta-hash=" in outputs
    bad = subprocess.run(["bash", "-c", step["run"]], cwd=repo, env={**env, "MODE": "model;id"},
                         capture_output=True, text=True, check=False)  # fmt: skip
    assert bad.returncode == 2 and "mode must be walk or model" in bad.stdout
