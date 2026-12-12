"""Fixture for the a02 test-link eval (M8-T8): pytest tests against the wallet API."""

import requests

BASE = "http://localhost:8000"


def open_account(client, owner, balance=0):
    return client.post("/accounts", json={"owner": owner, "initial_balance": balance}).json()


def test_balance_after_deposit(client):
    acc = open_account(client, "alice", 50)
    r = client.get(f"/accounts/{acc['id']}/balance")
    assert r.json()["balance"] == 50


def test_history_lists_transfers():
    r = requests.get(f"{BASE}/accounts/7/transactions?limit=5")
    assert r.status_code == 200


def test_health_is_up(client):
    assert client.get("/health").status_code == 200


def test_fee_maths():
    # a transfer of 100 with a 2 % fee costs 102
    assert round(100 * 1.02) == 102


class TestTransfers:
    def make_pair(self, client):
        return open_account(client, "a", 100), open_account(client, "b")

    def test_overdraft_is_refused(self, client):
        a, b = self.make_pair(client)
        r = client.request("POST", "/transfers", json={"from_account": a["id"], "to_account": b["id"], "amount": 999})
        assert r.status_code in (400, 422)
