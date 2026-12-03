-- The wallet store (M6-T3): the schema the API's records follow, before any change in
-- changes/. The demo app keeps them in memory; the columns and constraints are what a
-- database behind it would enforce.
CREATE TABLE accounts (
  id VARCHAR(36) PRIMARY KEY,
  owner VARCHAR(64) NOT NULL,
  balance NUMERIC(12, 2) NOT NULL DEFAULT 0
);

CREATE TABLE transfers (
  id INTEGER PRIMARY KEY,
  from_account VARCHAR(36) NOT NULL REFERENCES accounts (id),
  to_account VARCHAR(36) NOT NULL REFERENCES accounts (id),
  amount NUMERIC(12, 2) NOT NULL,
  booked_at TIMESTAMP NOT NULL
);
