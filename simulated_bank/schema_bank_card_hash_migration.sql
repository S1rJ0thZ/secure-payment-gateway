-- Existing simulated-bank installations only: run once before reseeding.
-- New installations that use schema_bank.sql already have this column/index.
ALTER TABLE simulated_bank_accounts
    ADD COLUMN card_number_hash VARCHAR(255) NULL AFTER account_number;
ALTER TABLE simulated_bank_accounts
    ADD UNIQUE KEY uq_bank_accounts_card_hash (card_number_hash);
