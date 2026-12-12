"""Fixture for the a02 test-link eval (M8-T8): tests through a client SDK, so no request
path is written in them. Code cannot link these; the a02 call may, with a quote."""

from wallet_sdk import Wallet

wallet = Wallet("http://localhost:8000")


def test_sdk_transfer():
    a = wallet.accounts.create(owner="dan", initial_balance=20)
    b = wallet.accounts.create(owner="eve")
    receipt = wallet.transfers.send(from_account=a.id, to_account=b.id, amount=5)
    assert receipt.amount == 5


def test_sdk_statement():
    statement = wallet.accounts.transactions(account_id=3)
    assert isinstance(statement, list)


def test_transfer_naming_only():
    """Transfers: checks the label shown for a transfer in the UI copy."""
    assert "transfer".title() == "Transfer"
