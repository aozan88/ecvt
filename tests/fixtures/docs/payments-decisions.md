# Payments decision log

Decisions of the payments team on the wallet API. Newest last.

## D-7 Self-transfers

Status: accepted, 2026-12-01

A transfer whose `from_account` equals its `to_account` is refused with 422 by
POST /transfers, whatever the `amount`.

## D-8 Transfer history order

Status: accepted, 2026-10-09

GET /accounts/42/transactions lists entries newest first.

## D-9 Daily limit

Status: accepted, 2026-12-02

`daily_transfer_limit` caps what one source account sends per UTC day through
`POST /transfers`. A transfer above it is refused with 422.

## D-10 Team rota

Who reviews payment incidents each week is kept in the on-call tool.

## D-11 Owner names

An account's `owner` is kept as written, without trimming.
