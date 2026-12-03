"""M6-T6: the Domain Map — the graph a change was mapped on, served by `ecvt serve`
and published as a static demo (`landing/map/`). The library is vendored and pinned
(ADR 0037). Offline, $0."""

import hashlib
import json
import re
import shutil
import sys

import pytest

from ecvt import trigger_server as ts
from ecvt.change_flow import write_prediction
from tests import test_change_flow
from tests.test_change_flow import FROZEN, ROOT, WALLET
from tests.test_trigger_server import _call, _fetch

sys.path.insert(0, str(ROOT / "scripts"))
import export_map

served = test_change_flow.served  # the fixture: a flow under `ecvt serve`

PAGE = ROOT / "ecvt" / "map.html"
LIB = ROOT / "ecvt" / "vendor" / "cytoscape.min.js"
LIB_SHA256 = "71fa9ebec21a7ca2c40cff6aacc30d1f6464e363662ad4b2c197e1adc770cd94"  # ADR 0037
PUBLISHED = ROOT / "landing" / "map"


# ------------------------------------------------------------------ library


def test_the_vendored_library_is_the_pinned_one():
    assert hashlib.sha256(LIB.read_bytes()).hexdigest() == LIB_SHA256
    assert (ROOT / "ecvt" / "vendor" / "LICENSE-cytoscape.txt").read_text().startswith("Copyright")
    assert (PUBLISHED / "vendor" / "cytoscape.min.js").read_bytes() == LIB.read_bytes()


def test_the_page_loads_nothing_from_another_origin():
    page = PAGE.read_text(encoding="utf-8")
    assert (
        '<script src="vendor/cytoscape.min.js"></script>' in page and "function addedNodes" in page
    )
    assert not re.search(r"""(src|href)=["']?(https?:)?//""", page)
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert sink not in page


# ------------------------------------------------------------------ static demo


def test_the_published_demo_is_current():
    assert export_map.check() == 0


def test_the_demo_page_is_the_served_page_in_static_mode():
    published = (PUBLISHED / "index.html").read_text(encoding="utf-8")
    assert published == export_map.static_page()
    assert 'const MODE = "static";' in published and 'const MODE = "api";' not in published


def test_the_demo_shows_every_benchmark_change_as_a_prediction():
    index = json.loads((PUBLISHED / "data" / "index.json").read_text(encoding="utf-8"))
    assert index["source"] == "prediction without a model (walk)"
    flows = [c["flow"] for c in index["changes"]]
    assert len(flows) == len(set(flows)) >= 8
    for flow in flows:
        view = json.loads((PUBLISHED / "data" / f"{flow}.json").read_text(encoding="utf-8"))
        graph = json.loads((PUBLISHED / "data" / f"{flow}.graph.json").read_text(encoding="utf-8"))
        ids = {n["id"] for n in graph["nodes"]}
        assert view["elements"]
        # an element missing from the graph (drawn before the change) is new in it: the
        # page draws it as an added node of its kind
        for e in view["elements"]:
            assert e["id"] in ids or (e["kind"] and e["label"]), (flow, e["id"])
        on_paths = {
            x for s in view["scenarios"] for e in s.get("path") or [] for x in (e["from"], e["to"])
        }
        assert on_paths <= ids, flow  # every drawn path stays on the graph


def test_the_demo_holds_no_local_path_and_no_truth():
    for path in (PUBLISHED / "data").iterdir():
        text = path.read_text(encoding="utf-8")
        for leak in ("/home/", "/root/", "/tmp/", "localhost", "truth.yaml", "expected_"):
            assert leak not in text, (path.name, leak)


def test_a_page_without_its_mode_marker_is_refused(tmp_path, monkeypatch):
    page = tmp_path / "map.html"
    page.write_text("<script>const MODE = 'x';</script>", encoding="utf-8")
    monkeypatch.setattr(export_map, "PAGE", page)
    with pytest.raises(ValueError, match="exactly once"):
        export_map.static_page()


# ------------------------------------------------------------------ prediction flow


def test_write_prediction_writes_a_flow_with_its_graph(tmp_path):
    flow = write_prediction(
        WALLET / "changes" / "c3-transfer-fee", FROZEN, tmp_path / "change-c3", root=ROOT
    )
    assert {p.name for p in flow.iterdir()} == {
        "change.json", "impact.json", "route.json", "scenarios.jsonl", "graph.json"}  # fmt: skip
    graph = json.loads((flow / "graph.json").read_text(encoding="utf-8"))
    assert {"nodes", "edges"} <= graph.keys() and graph["nodes"]


# ------------------------------------------------------------------ served


def test_the_map_page_and_library_are_public_with_a_strict_csp(served):
    url, _ = served
    status, headers, page = _fetch(f"{url}/map", token=None)
    assert status == 200 and b"Domain Map" in page
    assert headers["Content-Security-Policy"] == ts.MAP_CSP and headers["X-Frame-Options"] == "DENY"
    assert "default-src 'none'" in ts.MAP_CSP and "connect-src 'self'" in ts.MAP_CSP
    status, headers, lib = _fetch(f"{url}/vendor/cytoscape.min.js", token=None)
    assert status == 200 and lib == LIB.read_bytes() and "javascript" in headers["Content-Type"]
    assert _fetch(f"{url}/vendor/other.js", token=None)[0] == 404


def test_the_graph_is_served_behind_the_token(served):
    url, flows = served
    flow = flows / "change-c2-history-endpoint"
    path = f"{url}/changes/{flow.name}/graph"
    assert _call(path)[0] == 404  # the flow has no graph.json
    shutil.copyfile(
        PUBLISHED / "data" / "change-c2-history-endpoint.graph.json", flow / "graph.json"
    )
    status, graph = _call(path)
    assert status == 200 and graph["nodes"]
    assert _call(path, token=None)[0] == 401
    assert _call(f"{url}/changes/{flow.name}/graph/x")[0] == 404
