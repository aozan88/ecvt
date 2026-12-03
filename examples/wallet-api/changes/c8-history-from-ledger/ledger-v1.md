# Ledger integration — Wallet API

## Transfer events

Status: in production since 2026-09

Every successful `POST /transfers` sends one event to the ledger: the source,
the destination and the amount. A refused transfer sends none.

## Transaction history

`GET /accounts/{account_id}/transactions` is answered from the wallet's own
records. Each entry has `from`, `to` and `amount`, in the order the transfers were
made. An account with no transfers has an empty history.
