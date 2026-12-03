# Decision log — Wallet API

## D-1 Account identifiers

Status: accepted, 2026-09-01

Account ids are assigned by the service and are never reused.

## D-2 Transfer amounts

Status: accepted, 2026-09-01; revised 2026-12-02 (risk review)

`POST /transfers` accepts an `amount` greater than 0 and at most 10 000. Any other
amount is refused with 422 and moves no money.

## D-3 Balance reads

Status: accepted, 2026-09-08

Reading a balance returns the account's balance at the moment of the request.
