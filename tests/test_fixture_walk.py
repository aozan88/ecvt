"""The public fixture (M8-T12, gate G8-12a): init → doctor → graph → walk on a fresh
project, with no secret, as .github/workflows/fixture.yml runs it after `pip install .`."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "examples" / "fixture-library"


@pytest.mark.skipif(shutil.which("ecvt") is None, reason="the ecvt console script is not installed")
def test_a_new_project_goes_from_init_to_a_walked_change_with_no_secret(tmp_path):
    env = {**os.environ, "ANTHROPIC_API_KEY": "must-not-be-used"}  # the script unsets it
    done = subprocess.run(["bash", str(ROOT / "scripts" / "fixture_walk.sh"), str(FIXTURE), str(tmp_path / "library")],
                          env=env, capture_output=True, text=True, check=False, timeout=300)  # fmt: skip
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
    assert "FIXTURE WALK OK" in done.stdout and "OK (9 PASS · 1 SKIP)" in done.stdout
    config = yaml.safe_load((tmp_path / "library" / "ecvt.yaml").read_text())
    assert {s.get("send_to_model", False) for s in config["sources"]} == {False}  # init opens nothing to a model


def test_the_fixture_is_its_own_domain_and_its_scenarios_are_valid():
    from ecvt.openapi_reader import read_openapi
    from ecvt.schema import read_scenarios_jsonl

    ops = {(e.method, e.path) for e in read_openapi(FIXTURE / "openapi.json").endpoints}
    assert ("POST", "/loans") in ops and not any("account" in p for _, p in ops)
    scenarios = read_scenarios_jsonl(FIXTURE / "scenarios" / "scenarios.jsonl")
    assert len(scenarios) == 6 and all(s.id.startswith("lib-") for s in scenarios)
    assert sorted(p.name for p in (FIXTURE / "change").iterdir()) == ["config.yaml", "openapi.json"]


def test_the_fixture_workflow_needs_no_secret_and_fits_ten_minutes():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "fixture.yml").read_text())
    job = wf["jobs"]["install-init-walk"]
    assert job["timeout-minutes"] <= 10 and wf["permissions"] == {"contents": "read"}
    assert "secrets." not in (ROOT / ".github" / "workflows" / "fixture.yml").read_text()
    assert any(s.get("run") == "pip install --quiet ." for s in job["steps"])  # no dev extras
