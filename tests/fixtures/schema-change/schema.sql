-- A small wallet store: the schema before the change (M6-T1 fixture).
CREATE TABLE accounts (
  id VARCHAR(36) PRIMARY KEY,
  owner VARCHAR(64) NOT NULL,
  balance NUMERIC(12, 2) NOT NULL DEFAULT 0,
  CONSTRAINT non_negative CHECK (balance >= 0)
);

CREATE TABLE transfers (
  id INTEGER PRIMARY KEY,
  source VARCHAR(36) NOT NULL REFERENCES accounts (id),
  target VARCHAR(36) NOT NULL REFERENCES accounts (id),
  amount NUMERIC(12, 2) NOT NULL,
  memo TEXT DEFAULT 'n/a; none',
  CONSTRAINT positive CHECK (amount > 0)
);

CREATE INDEX transfers_source_idx ON transfers (source);
CREATE UNIQUE INDEX accounts_owner_uq ON accounts (owner);
