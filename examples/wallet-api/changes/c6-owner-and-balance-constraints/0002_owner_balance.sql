-- Migration 0002 (change c6): a shorter owner name, and no balance below zero.
BEGIN;
ALTER TABLE accounts ALTER COLUMN owner TYPE VARCHAR(32);
ALTER TABLE accounts ADD CONSTRAINT balance_non_negative CHECK (balance >= 0);
COMMIT;
