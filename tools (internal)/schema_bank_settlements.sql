-- Additive migration for simulated bank settlement tables.
-- Safe to run after setup_simulated_banks.sql without dropping existing bank data.

-- Attach the published demo cards only when their seeded accounts have no card.
UPDATE simulated_bank_a.simulated_bank_accounts SET card_number_hash =
    'scrypt:32768:8:1$sljVqzgqL2NdcCkp$183ea9217b739c8f2c9f5cb0248c9b8cdb80ddf01354a31b5e5701564767ecbb8b33f097c57d3f8cff8671e654bd58d09a2758e6eeb6ceef8f41e0046ac6e029'
WHERE account_number = 'A10000000001' AND card_number_hash IS NULL;
UPDATE simulated_bank_b.simulated_bank_accounts SET card_number_hash =
    'scrypt:32768:8:1$VSY696V346fyNz9n$153f25fe17105a2b53281d0dc52722dba4a1ced0ce8dff00e6f1467535e21878b2baf899178d7ba9a6f91e74b37f953033518440daf1c84052fa9fd515ff2edd'
WHERE account_number = 'B20000000001' AND card_number_hash IS NULL;
UPDATE simulated_bank_c.simulated_bank_accounts SET card_number_hash =
    'scrypt:32768:8:1$eyWnv4mJTghh8LnT$d74580d638aa25e4cd2f01fe2cc1a790444db9dcebe8931d2a9775fd181e475c796d817413f63a33df2b1be4c52369eb3644d2317b6d40c4204b90373c819718'
WHERE account_number = 'C30000000001' AND card_number_hash IS NULL;

-- simulated_bank_a: additive settlement tables; existing customers and authorisations remain intact.
CREATE TABLE IF NOT EXISTS simulated_bank_a.bank_debits (
    debit_id INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    debit_op_key VARCHAR(64) NOT NULL UNIQUE,
    authorisation_id INT UNSIGNED NOT NULL UNIQUE,
    amount DECIMAL(12,2) NOT NULL,
    currency CHAR(3) NOT NULL,
    signature VARCHAR(64) NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_debits_authorisation FOREIGN KEY (authorisation_id)
        REFERENCES simulated_bank_a.bank_authorisations(authorisation_id)
        ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT ck_debits_amount CHECK (amount > 0)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS simulated_bank_a.bank_reversals (
    reversal_id INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    reversal_op_key VARCHAR(64) NOT NULL UNIQUE,
    debit_id INT UNSIGNED NOT NULL UNIQUE,
    signature VARCHAR(64) NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_reversals_debit FOREIGN KEY (debit_id)
        REFERENCES simulated_bank_a.bank_debits(debit_id)
        ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS simulated_bank_a.bank_credits (
    credit_id INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    credit_op_key VARCHAR(64) NOT NULL UNIQUE,
    settlement_ref VARCHAR(64) NOT NULL UNIQUE,
    account_id INT UNSIGNED NOT NULL,
    amount DECIMAL(12,2) NOT NULL,
    currency CHAR(3) NOT NULL,
    signature VARCHAR(64) NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_credits_bank_account FOREIGN KEY (account_id)
        REFERENCES simulated_bank_a.simulated_bank_accounts(account_id)
        ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT ck_credits_amount CHECK (amount > 0)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS simulated_bank_a.bank_operation_results (
    operation_key VARCHAR(64) NOT NULL PRIMARY KEY,
    action ENUM('debit','credit','reversal') NOT NULL,
    request_hash CHAR(64) NOT NULL,
    status ENUM('completed','declined') NOT NULL,
    response_json TEXT NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- simulated_bank_b: additive settlement tables; existing customers and authorisations remain intact.
CREATE TABLE IF NOT EXISTS simulated_bank_b.bank_debits (
    debit_id INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    debit_op_key VARCHAR(64) NOT NULL UNIQUE,
    authorisation_id INT UNSIGNED NOT NULL UNIQUE,
    amount DECIMAL(12,2) NOT NULL,
    currency CHAR(3) NOT NULL,
    signature VARCHAR(64) NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_debits_authorisation FOREIGN KEY (authorisation_id)
        REFERENCES simulated_bank_b.bank_authorisations(authorisation_id)
        ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT ck_debits_amount CHECK (amount > 0)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS simulated_bank_b.bank_reversals (
    reversal_id INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    reversal_op_key VARCHAR(64) NOT NULL UNIQUE,
    debit_id INT UNSIGNED NOT NULL UNIQUE,
    signature VARCHAR(64) NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_reversals_debit FOREIGN KEY (debit_id)
        REFERENCES simulated_bank_b.bank_debits(debit_id)
        ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS simulated_bank_b.bank_credits (
    credit_id INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    credit_op_key VARCHAR(64) NOT NULL UNIQUE,
    settlement_ref VARCHAR(64) NOT NULL UNIQUE,
    account_id INT UNSIGNED NOT NULL,
    amount DECIMAL(12,2) NOT NULL,
    currency CHAR(3) NOT NULL,
    signature VARCHAR(64) NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_credits_bank_account FOREIGN KEY (account_id)
        REFERENCES simulated_bank_b.simulated_bank_accounts(account_id)
        ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT ck_credits_amount CHECK (amount > 0)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS simulated_bank_b.bank_operation_results (
    operation_key VARCHAR(64) NOT NULL PRIMARY KEY,
    action ENUM('debit','credit','reversal') NOT NULL,
    request_hash CHAR(64) NOT NULL,
    status ENUM('completed','declined') NOT NULL,
    response_json TEXT NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- simulated_bank_c: additive settlement tables; existing customers and authorisations remain intact.
CREATE TABLE IF NOT EXISTS simulated_bank_c.bank_debits (
    debit_id INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    debit_op_key VARCHAR(64) NOT NULL UNIQUE,
    authorisation_id INT UNSIGNED NOT NULL UNIQUE,
    amount DECIMAL(12,2) NOT NULL,
    currency CHAR(3) NOT NULL,
    signature VARCHAR(64) NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_debits_authorisation FOREIGN KEY (authorisation_id)
        REFERENCES simulated_bank_c.bank_authorisations(authorisation_id)
        ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT ck_debits_amount CHECK (amount > 0)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS simulated_bank_c.bank_reversals (
    reversal_id INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    reversal_op_key VARCHAR(64) NOT NULL UNIQUE,
    debit_id INT UNSIGNED NOT NULL UNIQUE,
    signature VARCHAR(64) NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_reversals_debit FOREIGN KEY (debit_id)
        REFERENCES simulated_bank_c.bank_debits(debit_id)
        ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS simulated_bank_c.bank_credits (
    credit_id INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    credit_op_key VARCHAR(64) NOT NULL UNIQUE,
    settlement_ref VARCHAR(64) NOT NULL UNIQUE,
    account_id INT UNSIGNED NOT NULL,
    amount DECIMAL(12,2) NOT NULL,
    currency CHAR(3) NOT NULL,
    signature VARCHAR(64) NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_credits_bank_account FOREIGN KEY (account_id)
        REFERENCES simulated_bank_c.simulated_bank_accounts(account_id)
        ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT ck_credits_amount CHECK (amount > 0)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS simulated_bank_c.bank_operation_results (
    operation_key VARCHAR(64) NOT NULL PRIMARY KEY,
    action ENUM('debit','credit','reversal') NOT NULL,
    request_hash CHAR(64) NOT NULL,
    status ENUM('completed','declined') NOT NULL,
    response_json TEXT NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;
