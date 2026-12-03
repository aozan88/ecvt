# Decision log — Wallet API

## D-1 Account identifiers

Status: accepted, 2026-09-01

Account ids are assigned by the service and are never reused.

## D-2 Transfer amounts

Status: accepted, 2026-09-01

`POST /transfers` does not bound a transfer's `amount`: the service moves what it
is asked to move, and checking the amount is left to the client.

## D-3 Balance reads

Status: accepted, 2026-09-08

A balance read returns the current balance of the account.
