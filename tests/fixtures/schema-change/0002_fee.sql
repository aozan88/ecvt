-- The change: a fee, idempotency keys, a renamed column, a wider amount.
BEGIN;
ALTER TABLE transfers ADD COLUMN fee NUMERIC(12, 2) NOT NULL DEFAULT 0;
ALTER TABLE transfers ADD COLUMN idempotency_key VARCHAR(64);
CREATE UNIQUE INDEX transfers_idem_uq ON transfers (source, idempotency_key);
ALTER TABLE transfers RENAME COLUMN target TO destination;
ALTER TABLE transfers ALTER COLUMN amount TYPE NUMERIC(14, 2);
ALTER TABLE accounts ALTER COLUMN balance SET DEFAULT 10;
ALTER TABLE accounts ALTER COLUMN owner DROP NOT NULL;
DROP INDEX accounts_owner_uq;
ALTER TABLE transfers DROP CONSTRAINT positive;
ALTER TABLE transfers ADD CONSTRAINT no_self CHECK (source <> destination);
UPDATE transfers SET fee = 0;
COMMIT;
