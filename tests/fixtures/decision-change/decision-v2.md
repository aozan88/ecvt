# Decision log — payments

## D-7 Self-transfers

Status: accepted, 2026-10-02 (payments team); revised 2026-12-01

A transfer whose source and destination are the same account is refused with
422, whatever the amount. A refused self-transfer changes no balance and adds no
entry to the transaction history.

## D-8 Transfer history order

Status: accepted, 2026-10-09

The transaction history of an account lists entries newest first.

## D-9 Transfer memo

Status: accepted, 2026-12-01

A transfer may carry a memo of at most 140 characters; a longer memo is refused
with 422.
