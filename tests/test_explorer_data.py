"""The published Run Explorer data (landing/explorer/data) is complete and consistent."""

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "landing" / "explorer" / "data"


def _module():
    spec = importlib.util.spec_from_file_location(
        "export_explorer", ROOT / "scripts" / "export_explorer.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_check_passes():
    assert _module().check() == 0


def test_totals_match_published_figures():
    totals = json.loads((DATA / "index.json").read_text())["totals"]
    # README / landing: median 6 of 10 over 20 judge-graded chain runs, range 4–7.
    assert (
        totals["runs"],
        totals["caught_min"],
        totals["caught_median"],
        totals["caught_max"],
    ) == (20, 4, 6, 7)
    assert totals["caught_mean"] == 5.7


def test_no_local_paths_or_secrets():
    for path in DATA.rglob("*.json"):
        text = path.read_text()
        for needle in ("/home/", "/root/", "sk-ant", "localhost", "@"):
            assert needle not in text, f"{needle!r} in {path.name}"
