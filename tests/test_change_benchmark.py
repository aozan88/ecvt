"""The change benchmark (examples/wallet-api/changes, M5-T1) is complete and true.

Structure: every change has its input and its labelled answer, and the labels refer
to the frozen scenario set. Truth: each after-version behaves as its document says,
except for the one defect its truth.yaml lists, and the main app at its default
config is the API the static benchmark measured.
"""

import importlib.util
import json
import re
import uuid
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from ecvt.schema import read_scenarios_jsonl

ROOT = Path(__file__).resolve().parents[1]
WALLET = ROOT / "examples" / "wallet-api"
CHANGES = WALLET / "changes"
FROZEN = WALLET / "scenarios" / "frozen-v1.jsonl"
CHANGE_IDS = sorted(p.name for p in CHANGES.iterdir() if p.is_dir() and (p / "change.yaml").exists())
CLASSES = ("invalidated", "rerun", "ambiguous")


def _yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _client(app_file: Path, monkeypatch, config: Path | None = None) -> TestClient:
    """A fresh instance of an app module: its in-memory state starts empty."""
    if config is not None:
        monkeypatch.setenv("WALLET_CONFIG", str(config))
    else:
        monkeypatch.delenv("WALLET_CONFIG", raising=False)
    spec = importlib.util.spec_from_file_location(f"wallet_{uuid.uuid4().hex}", app_file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return TestClient(module.app)


def _account(client: TestClient, balance: float) -> str:
    return client.post("/accounts", json={"owner": "t", "initial_balance": balance}).json()["id"]


def _balance(client: TestClient, account: str) -> float:
    return client.get(f"/accounts/{account}/balance").json()["balance"]


def _send(client: TestClient, src: str, dst: str, amount: float, **extra):
    return client.post("/transfers", json={"from_account": src, "to_account": dst, "amount": amount, **extra})


# ------------------------------------------------------------------ structure


def test_frozen_set_is_28_valid_scenarios():
    scenarios = read_scenarios_jsonl(FROZEN)
    assert [s.id for s in scenarios] == [f"fz-{i:02d}" for i in range(1, 29)]


def test_five_changes_of_the_planned_kinds():
    kinds = sorted(_yaml(CHANGES / c / "change.yaml")["kind"] for c in CHANGE_IDS)
    assert kinds == ["api", "api", "business_rule", "config", "config"]  # ROADMAP M5-T1


@pytest.mark.parametrize("change", CHANGE_IDS)
def test_change_input_is_complete(change):
    data = _yaml(CHANGES / change / "change.yaml")
    assert data["id"] == change and data["document"].strip() and data["title"]
    for side in ("contract", "config"):
        for path in (data.get(side) or {}).values():
            assert (CHANGES / change / path).resolve().exists(), path
    run = data["run"]
    assert (CHANGES / change / (run.get("app") or run.get("config"))).exists()
    assert "truth" not in json.dumps(data).lower(), "the input must not point at the answer"


@pytest.mark.parametrize("change", CHANGE_IDS)
def test_labels_refer_to_the_frozen_set_once_each(change):
    truth = _yaml(CHANGES / change / "truth.yaml")
    ids = {s.id for s in read_scenarios_jsonl(FROZEN)}
    labelled = [item["id"] for cls in CLASSES for item in truth[cls]]
    assert truth["change"] == change
    assert set(labelled) <= ids
    assert len(labelled) == len(set(labelled)), "a scenario is in two classes"
    assert all(item["reason"].strip() for cls in CLASSES for item in truth[cls])
    bugs = {b["id"] for b in truth["bugs"]}
    assert len(bugs) == 1 and truth["new"]
    assert {n["reveals"] for n in truth["new"] if "reveals" in n} <= bugs
    assert len({n["id"] for n in truth["new"]}) == len(truth["new"])


def test_no_agent_or_core_code_reads_the_answers():
    # Scoring code will live in scripts/; agents, core and plugins never name the file.
    for folder in ("ecvt", "agents", "plugins"):
        for path in (ROOT / folder).rglob("*.py"):
            assert not re.search(r"(?<!ground_)truth\.yaml", path.read_text(encoding="utf-8")), path


# ------------------------------------------------------------------ the API before


def test_default_config_is_the_measured_api(monkeypatch):
    client = _client(WALLET / "app.py", monkeypatch)
    assert client.app.openapi() == json.loads((WALLET / "openapi.json").read_text())
    a, b = _account(client, 100), _account(client, 0)
    assert _send(client, a, b, 30).json()["from_balance"] == 70
    assert _send(client, a, a, 25).status_code == 200  # GT-08 still there
    assert client.get(f"/accounts/{a}/transactions").json()[0] == {"from": a, "to": b, "amount": 30}


@pytest.mark.parametrize("change", ["c1-idempotency-key", "c2-history-endpoint"])
def test_after_contract_matches_after_app(change, monkeypatch):
    client = _client(CHANGES / change / "app.py", monkeypatch)
    assert client.app.openapi() == json.loads((CHANGES / change / "openapi.json").read_text())


# ------------------------------------------------------------------ each change after


def test_c1_idempotency_key(monkeypatch):
    c = _client(CHANGES / "c1-idempotency-key" / "app.py", monkeypatch)
    a, b = _account(c, 100), _account(c, 0)
    first = _send(c, a, b, 10, idempotency_key="k1").json()
    assert _send(c, a, b, 10, idempotency_key="k1").json() == first
    assert _balance(c, a) == 90  # once
    other = _send(c, a, b, 50, idempotency_key="k1")
    assert (other.status_code, other.json()) == (200, first)  # c1-b1: should be 409
    assert _send(c, a, b, 10).status_code == _send(c, a, b, 10).status_code == 200
    assert _balance(c, a) == 70  # keyless replays are processed every time
    assert _send(c, a, b, 1, idempotency_key="").status_code == 422
    assert _send(c, a, b, 1, idempotency_key="x" * 65).status_code == 422


def test_c2_history_endpoint(monkeypatch):
    c = _client(CHANGES / "c2-history-endpoint" / "app.py", monkeypatch)
    a, b = _account(c, 100), _account(c, 0)
    _send(c, a, b, 30)
    assert c.get(f"/accounts/{a}/transactions").status_code == 404
    assert c.get("/transactions", params={"account_id": b}).json() == [{"from": a, "to": b, "amount": 30}]
    assert c.get("/transactions").status_code == 422
    unknown = c.get("/transactions", params={"account_id": "nope"})
    assert (unknown.status_code, unknown.json()) == (200, [])  # c2-b1: should be 404


def test_c3_transfer_fee(monkeypatch):
    c = _client(WALLET / "app.py", monkeypatch, CHANGES / "c3-transfer-fee" / "config.yaml")
    a, b = _account(c, 100), _account(c, 0)
    r = _send(c, a, b, 30).json()
    assert (round(r["from_balance"], 2), r["to_balance"], r["amount"]) == (69.55, 30, 30)
    assert c.get(f"/accounts/{a}/transactions").json() == [{"from": a, "to": b, "amount": 30}]
    tiny, one = _account(c, 10), _account(c, 10)
    assert _send(c, tiny, b, 0.10).json()["from_balance"] == pytest.approx(9.90)  # c3-b1: 9.89
    assert _send(c, one, b, 1.00).json()["from_balance"] == pytest.approx(8.99)  # c3-b1: 8.98


def test_c4_daily_limit(monkeypatch):
    c = _client(WALLET / "app.py", monkeypatch, CHANGES / "c4-daily-limit" / "config.yaml")
    a, b, d = _account(c, 1000), _account(c, 0), _account(c, 1000)
    assert _send(c, a, b, 400).status_code == 200
    assert _send(c, a, b, 200).status_code == 200  # c4-b1: should be 422 (600 > 500)
    assert _send(c, a, b, 1).status_code == 422
    assert _send(c, d, b, 600).status_code == 200  # c4-b1: a single 600 passes too
    assert _balance(c, a) == 400


def test_c5_no_self_transfer(monkeypatch):
    c = _client(CHANGES / "c5-no-self-transfer" / "app.py", monkeypatch)
    a = _account(c, 100)
    assert _send(c, a, a, 25).status_code == 422
    assert _send(c, a, a, 0).status_code == 422
    assert _balance(c, a) == 100
    assert c.get(f"/accounts/{a}/transactions").json() != []  # c5-b1: should be empty
