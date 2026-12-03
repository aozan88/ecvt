# Ledger integration

The wallet reports every accepted transfer to the ledger service.

## Transfer events

After POST /transfers succeeds, one `transfer.accepted` event is sent with the
`amount` and both accounts. A refused transfer sends no event.

## Balance reconciliation

Each night the ledger compares its totals with GET /accounts/{account_id}/balance.
