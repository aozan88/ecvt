"""Distribution (M8-T11): the DCO check, the workflows' least privilege and pinned
actions, the release's guard, the CI templates and the image's contents."""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))

spec = importlib.util.spec_from_file_location("dco_check", ROOT / "scripts" / "dco_check.py")
dco = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dco)


def _commit(sha: str, author: str, message: str) -> dict:
    return {"sha": sha, "commit": {"author": {"name": "A", "email": author}, "message": message}}


AUTHOR = "dev" + "@" + "example.org"


# ------------------------------------------------------------------ DCO


def test_a_commit_signed_off_by_its_author_passes():
    signed = _commit("a" * 40, AUTHOR, f"fix: x\n\nSigned-off-by: A Dev <{AUTHOR.upper()}>\n")
    assert dco.problems([signed]) == []


@pytest.mark.parametrize(("message", "why"), [
    ("fix: x\n", "no Signed-off-by"),
    ("fix: x\n\nSigned-off-by: B <other" + "@" + "example.org>\n", "not by its author"),
    ("fix: x\n\nsigned off by me\n", "no Signed-off-by"),
])  # fmt: skip
def test_a_missing_or_borrowed_sign_off_fails(message, why):
    [problem] = dco.problems([_commit("b" * 40, AUTHOR, message)])
    assert problem.startswith("bbbbbbbbbb: ") and why in problem and AUTHOR not in problem  # no address echoed


def test_paginated_api_output_is_read_page_by_page(monkeypatch, capsys):
    ok = _commit("c" * 40, AUTHOR, f"x\n\nSigned-off-by: A <{AUTHOR}>")
    pages = json.dumps([ok]) + "\n" + json.dumps([_commit("d" * 40, AUTHOR, "y")])
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO(pages))
    assert dco.main() == 1
    assert "1 of 2 commit(s)" in capsys.readouterr().out


def test_the_dco_workflow_skips_members_and_runs_the_bases_checker():
    wf = yaml.safe_load((ROOT / ".github/workflows/dco.yml").read_text())
    events = wf.get("on", wf.get(True))
    assert "pull_request" in events and "pull_request_target" not in events
    job = wf["jobs"]["dco"]
    assert "OWNER" in job["if"] and "MEMBER" in job["if"]
    assert job["steps"][0]["with"]["ref"] == "${{ github.event.pull_request.base.sha }}"
    assert "Signed-off-by" in (ROOT / "CONTRIBUTING.md").read_text()


# ------------------------------------------------------------------ workflows


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_every_workflow_declares_least_privilege(path):
    wf = yaml.safe_load(path.read_text())
    assert "permissions" in wf, path.name
    assert wf["permissions"] in ({"contents": "read"}, {"contents": "read", "pull-requests": "read"},
                                 {"contents": "read", "pages": "write", "id-token": "write"})  # fmt: skip


@pytest.mark.parametrize("path", [*WORKFLOWS, ROOT / "action.yml"], ids=lambda p: p.name)
def test_every_outside_action_is_pinned_to_a_commit(path):
    for line in path.read_text().splitlines():
        m = re.match(r"\s*-?\s*uses:\s*(\S+)", line)
        if m and not m.group(1).startswith("./"):
            assert re.search(r"@[0-9a-f]{40}\b", m.group(1)), line
            assert re.search(r"#\s*v\d", line), f"no version comment: {line}"


def test_only_the_release_can_publish_and_pypi_waits_for_the_owner():
    rel = yaml.safe_load((ROOT / ".github/workflows/release.yml").read_text())
    jobs = rel["jobs"]
    assert jobs["pypi"]["permissions"] == {"id-token": "write"}  # trusted publishing, no stored token
    assert "vars.ECVT_PYPI_PUBLISH == 'true'" in jobs["pypi"]["if"]
    assert jobs["pypi"]["environment"]["name"] == "pypi"
    assert jobs["image"]["permissions"]["packages"] == "write"
    [push] = [s for s in jobs["image"]["steps"] if "build-push-action" in s.get("uses", "")]
    assert push["with"]["push"] == "${{ github.ref_type == 'tag' }}" and push["with"]["sbom"] is True
    for name, path in ((p.name, p) for p in WORKFLOWS if p.name != "release.yml"):
        text = path.read_text()
        assert "packages: write" not in text and "pypi-publish" not in text, name


def test_ci_scans_the_runtime_set_sbom_vulnerabilities_licences():
    ci = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
    runs = " ".join(s.get("run", "") for s in ci["jobs"]["supply-chain"]["steps"])
    assert "cyclonedx-py environment" in runs and "pip-audit" in runs and "--allow-only" in runs
    assert "GPL" not in runs  # an allow list, not a deny list: anything unknown fails


# ------------------------------------------------------------------ templates and image


@pytest.mark.parametrize("name", ["gitlab-ci.yml", "azure-pipelines.yml"])
def test_ci_templates_walk_by_default_and_keep_pr_text_in_files(name):
    text = (ROOT / "templates" / "ci" / name).read_text()
    yaml.safe_load(text)
    assert "--title-file" in text and "--body-file" in text and "ecvt pr prepare" in text
    assert re.search(r"(?i)mode:?\s*walk", text)
    assert "--config" in text and "examples/wallet-api" not in text
    for line in text.splitlines():  # MR / PR text only ever printed into a file
        if "TITLE" in line or "DESCRIPTION" in line:
            assert line.strip().startswith(("- printf", "#")) or "=" not in line, line


def test_the_image_ships_only_the_package_and_runs_unprivileged():
    docker = (ROOT / "Dockerfile").read_text()
    ignore = (ROOT / ".dockerignore").read_text().split()
    assert ignore[ignore.index("*") + 1:][:6] == ["!pyproject.toml", "!README.md", "!LICENSE", "!ecvt/",
                                                    "!agents/", "!plugins/"]  # fmt: skip
    assert "USER ecvt" in docker and 'ENTRYPOINT ["ecvt"]' in docker and "ANTHROPIC_API_KEY=" not in docker


def test_pr_is_a_subcommand_of_the_installed_cli(capsys):
    from ecvt.cli import main

    with pytest.raises(SystemExit):
        main(["pr", "--help"])
    assert "usage: ecvt pr" in capsys.readouterr().out
