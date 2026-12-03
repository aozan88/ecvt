# Ledger integration — Wallet API

## Transfer events

Status: in production since 2026-09

Every successful `POST /transfers` sends one event to the ledger: the source,
the destination and the amount. A refused transfer sends none.

## Transaction history

Status: from release 2026-12

`GET /accounts/{account_id}/transactions` is answered from the ledger. Each entry
has `id`, `from`, `to`, `amount` and `booked_at` (ISO 8601, UTC), newest first.
An account with no transfers has an empty history; an account that does not
exist is answered with 404.
