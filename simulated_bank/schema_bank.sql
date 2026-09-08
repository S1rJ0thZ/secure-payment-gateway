-- Schema for the standalone simulated bank service.
--
-- These tables belong to the bank, not to VeloraGate. Nothing here references
-- a VeloraGate table, so the bank can be created, migrated, and dropped
-- independently of the payment gateway.

CREATE TABLE IF NOT EXISTS simulated_banks (
    bank_id      INT UNSIGNED NOT NULL AUTO_INCREMENT,
    bank_code    VARCHAR(20)  NOT NULL,
    bank_name    VARCHAR(150) NOT NULL,
    api_key_hash VARCHAR(255) NOT NULL,
    status       ENUM('active', 'inactive') NOT NULL DEFAULT 'active',
    created_at   DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (bank_id),
    UNIQUE KEY uq_simulated_banks_code (bank_code)
) ENGINE = InnoDB;

CREATE TABLE IF NOT EXISTS simulated_bank_accounts (
    account_id           INT UNSIGNED  NOT NULL AUTO_INCREMENT,
    bank_id              INT UNSIGNED  NOT NULL,
    account_number       VARCHAR(34)   NOT NULL,
    card_number_hash     VARCHAR(255)  NULL,
    account_holder_name  VARCHAR(150)  NOT NULL,
    account_holder_email VARCHAR(255)  NULL,
    balance              DECIMAL(12,2) NOT NULL DEFAULT 0.00,
    currency             CHAR(3)       NOT NULL DEFAULT 'SGD',
    status               ENUM('active', 'frozen', 'closed') NOT NULL DEFAULT 'active',
    created_at           DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (account_id),
    UNIQUE KEY uq_bank_accounts_number (account_number),
    UNIQUE KEY uq_bank_accounts_card_hash (card_number_hash),
    CONSTRAINT fk_bank_accounts_bank
        FOREIGN KEY (bank_id) REFERENCES simulated_banks (bank_id)
        ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE = InnoDB;

CREATE TABLE IF NOT EXISTS bank_authorisations (
    authorisation_id INT UNSIGNED  NOT NULL AUTO_INCREMENT,
    bank_id          INT UNSIGNED  NOT NULL,
    account_id       INT UNSIGNED  NULL,
    transaction_ref  VARCHAR(64)   NOT NULL,
    idempotency_key  VARCHAR(64)   NOT NULL,
    amount           DECIMAL(12,2) NOT NULL,
    currency         CHAR(3)       NOT NULL DEFAULT 'SGD',
    decision         ENUM('approved', 'declined', 'error') NOT NULL,
    decline_reason   VARCHAR(100)  NULL,
    signature        VARCHAR(64)   NOT NULL,
    created_at       DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (authorisation_id),
    -- Enforces idempotency at the database level, so a duplicated request
    -- cannot debit an account twice even under concurrent load.
    UNIQUE KEY uq_bank_auth_idempotency (idempotency_key),
    KEY idx_bank_auth_txn_ref (transaction_ref),
    CONSTRAINT fk_bank_auth_bank
        FOREIGN KEY (bank_id) REFERENCES simulated_banks (bank_id)
        ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_bank_auth_account
        FOREIGN KEY (account_id) REFERENCES simulated_bank_accounts (account_id)
        ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE = InnoDB;
