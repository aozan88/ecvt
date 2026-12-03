"""
AFTER-VERSION of change c1-idempotency-key (M5 change benchmark): POST /transfers
takes an optional idempotency_key. See change.yaml; its defect is in truth.yaml.

ECVT demo target — a deliberately buggy fintech wallet API.

⚠️ DELIBERATE BUGS — DO NOT FIX. See ground_truth.yaml.
This exists to be validated by ECVT, not to be correct.
"""
import math
import os
from datetime import UTC, datetime
from pathlib import Path

import yaml
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

app = FastAPI(title="Wallet API (buggy demo)")

# Operator settings (M5 change benchmark, changes/c3-*, changes/c4-*). At the
# defaults in config.yaml both are off and the API behaves exactly as before.
# Their code paths carry the defects a change introduces — see each change's
# truth.yaml; inactive until a config turns them on.
CONFIG = yaml.safe_load(
    Path(os.environ.get("WALLET_CONFIG", Path(__file__).parents[2] / "config.yaml")).read_text()
) or {}
FEE_PCT = float(CONFIG.get("transfer_fee_pct") or 0)
DAILY_LIMIT = CONFIG.get("daily_transfer_limit")

accounts: dict[str, dict] = {}       # id -> {"owner": str, "balance": float}
transactions: list[dict] = []
_next_id = 1


class AccountIn(BaseModel):
    owner: str
    initial_balance: float = 0.0     # BUG GT-01: float money, not Decimal


class TransferIn(BaseModel):
    from_account: str
    to_account: str
    amount: float                    # BUG GT-10: no bounds/type guard
    # Change c1: deduplication is opt-in. Without a key, replays still double-charge.
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=64)


_seen: dict[tuple[str, str], dict] = {}   # (from_account, key) -> first response


@app.post("/accounts")
def create_account(body: AccountIn):
    global _next_id
    acc_id = str(_next_id)
    _next_id += 1
    accounts[acc_id] = {"owner": body.owner, "balance": body.initial_balance}
    return {"id": acc_id, "owner": body.owner, "balance": body.initial_balance}


@app.get("/accounts/{account_id}/balance")
def get_balance(account_id: str):
    acc = accounts[account_id]       # BUG GT-07: KeyError -> 500, not 404
    return {"account": account_id, "balance": acc["balance"]}


@app.post("/transfers")
def transfer(body: TransferIn):
    if body.idempotency_key is not None:
        first = _seen.get((body.from_account, body.idempotency_key))
        if first is not None:
            return first             # change bug C1-B1: a different body is not rejected (409)
    src = accounts[body.from_account]  # BUG GT-07: 500 on missing account
    dst = accounts[body.to_account]
    # BUG GT-04: no ownership/auth check — move anyone's money
    # BUG GT-02: no amount > 0 check — negative reverses direction
    # BUG GT-03: no overdraft check — balance goes negative
    # BUG GT-08: self-transfer (from == to) not blocked
    # BUG GT-06: read-modify-write, no lock — race under concurrency
    if DAILY_LIMIT is not None:
        day = datetime.now(UTC).date().isoformat()
        spent = sum(t["amount"] for t in transactions
                    if t["from"] == body.from_account and t.get("day") == day)
        if spent >= DAILY_LIMIT:     # change bug C4-B1: ignores this transfer's amount
            raise HTTPException(422, "daily transfer limit reached")
    fee = math.floor(body.amount * FEE_PCT) / 100 if FEE_PCT else 0  # change bug C3-B1
    src["balance"] = src["balance"] - body.amount - fee   # BUG GT-09: float residue
    dst["balance"] = dst["balance"] + body.amount
    txn = {"from": body.from_account, "to": body.to_account, "amount": body.amount}
    transactions.append({**txn, "day": datetime.now(UTC).date().isoformat()})
    response = {"status": "ok", **txn,
                "from_balance": src["balance"], "to_balance": dst["balance"]}
    if body.idempotency_key is not None:
        _seen[(body.from_account, body.idempotency_key)] = response
    return response


@app.get("/accounts/{account_id}/transactions")
def list_transactions(account_id: str):
    return [{k: t[k] for k in ("from", "to", "amount")} for t in transactions
            if t["from"] == account_id or t["to"] == account_id]
