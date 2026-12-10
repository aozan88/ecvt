"""Published figures and links (M7-T4, gate G7): every figure has one command, every
doc that publishes a result names it, and README / case study links resolve."""

from __future__ import annotations

import importlib.util
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("reproduce", ROOT / "scripts" / "reproduce.py")
rp = importlib.util.module_from_spec(_spec)
sys.modules["reproduce"] = rp  # dataclasses look their module up
_spec.loader.exec_module(rp)

LINK = re.compile(r"\]\(([^)#\s]+)(?:#[^)]*)?\)")
DOCS = ["README.md", "docs/09-evaluation/case-study.md", "docs/02-architecture/diagrams/README.md"]


def test_every_published_figure_is_reproducible():
    assert rp.check() == []


def test_check_names_a_flag_the_script_does_not_have(monkeypatch):
    bad = rp.Figure("x", None, [["python", "scripts/eval_runner.py", "--no-such-flag"]], "$0")
    monkeypatch.setattr(rp, "FIGURES", {**rp.FIGURES, "bad": bad})
    assert "bad: scripts/eval_runner.py has no --no-such-flag" in rp.check()


def test_a_figure_prints_its_steps_and_runs_nothing(monkeypatch, capsys):
    monkeypatch.setattr(rp.subprocess, "run", lambda *a, **k: pytest.fail("ran a step"))
    assert rp.main(["change-impact-v2"]) == 0
    out = capsys.readouterr().out
    assert "python scripts/change_benchmark.py --set v2 --arm ecvt --runs 10" in out
    assert out.rstrip().endswith("python scripts/change_benchmark.py --set v2 --report")


def test_run_stops_at_the_first_failing_step(monkeypatch):
    calls = []

    def fake(cmd, **_):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 3 if len(calls) == 2 else 0)

    monkeypatch.setattr(rp.subprocess, "run", fake)
    assert rp.main(["baseline", "--run"]) == 3
    assert len(calls) == 2


def test_the_private_replay_runs_only_with_a_manifest(tmp_path, monkeypatch):
    monkeypatch.setattr(rp.subprocess, "run", lambda *a, **k: pytest.fail("ran a step"))
    with pytest.raises(SystemExit, match="--manifest"):
        rp.main(["ikys-replay", "--run"])
    steps = [rp.resolve(s, tmp_path / "m.yaml") for s in rp.FIGURES["ikys-replay"].steps]
    assert steps[1][2] == str(tmp_path / "m.yaml")
    assert steps[1][-1] == str(tmp_path / "replay" / "rates.json")


def test_the_ikys_knowledge_figure_reads_the_model_run_beside_the_manifest(tmp_path):
    model = [rp.resolve(s, tmp_path / "m.yaml") for s in rp.FIGURES["ikys-m7"].steps][-1]
    (step,) = [rp.resolve(s, tmp_path / "m.yaml") for s in rp.FIGURES["ikys-knowledge"].steps]
    assert model[model.index("--out") + 1] == step[step.index("--knowledge") + 1] == str(tmp_path / "replay-model")
    assert step[-1] == str(tmp_path / "knowledge.json")
    assert not any(a in rp.PLACEHOLDERS for f in ("ikys-m7", "ikys-knowledge")
                   for s in rp.FIGURES[f].steps for a in rp.resolve(s, tmp_path / "m.yaml"))  # fmt: skip


@pytest.mark.parametrize("doc", DOCS)
def test_relative_links_resolve(doc):
    path = ROOT / doc
    broken = [
        link
        for link in LINK.findall(path.read_text(encoding="utf-8"))
        if "://" not in link and not (path.parent / link).exists()
    ]
    assert broken == []


def test_readme_carries_the_ikys_upper_bound_note():
    limits = (ROOT / "README.md").read_text(encoding="utf-8").split("## Limitations", 1)[1]
    assert "IKYS recall is an upper bound" in limits


def test_a_measurement_doc_needs_a_reproduce_line_whatever_its_headings(tmp_path, monkeypatch):
    """change-impact-m7.md published four tables under other headings than `## Result`,
    and the first check let it through."""
    docs = tmp_path / "docs" / "09-evaluation"
    docs.mkdir(parents=True)
    (docs / "new-figures.md").write_text("## Router comparison\n\n| a | b |\n|---|---|\n| 1 | 2 |\n")
    (docs / "case-study.md").write_text("cites figures only\n")
    (tmp_path / "README.md").write_text("")
    monkeypatch.setattr(rp, "ROOT", tmp_path)
    monkeypatch.setattr(rp, "FIGURES", {})
    assert rp.check() == ["docs/09-evaluation/new-figures.md: publishes figures with no reproduce line"]
