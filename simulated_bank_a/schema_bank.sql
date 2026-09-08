-- Simulated Bank A database schema.
-- Customer identity is bank-scoped: customer_reference is unique inside this bank.

CREATE DATABASE IF NOT EXISTS simulated_bank_a
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;

USE simulated_bank_a;

CREATE TABLE IF NOT EXISTS simulated_banks (
    bank_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    bank_code VARCHAR(20) NOT NULL,
    bank_name VARCHAR(150) NOT NULL,
    api_key_hash VARCHAR(255) NOT NULL,
    status ENUM('active', 'inactive') NOT NULL DEFAULT 'active',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (bank_id),
    UNIQUE KEY uq_simulated_banks_code (bank_code)
) ENGINE = InnoDB;

CREATE TABLE IF NOT EXISTS simulated_bank_customers (
    customer_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    bank_id INT UNSIGNED NOT NULL,
    customer_reference VARCHAR(32) NOT NULL,
    full_name VARCHAR(150) NOT NULL,
    email VARCHAR(255) NULL,
    phone_number VARCHAR(32) NULL,
    date_of_birth DATE NULL,
    status ENUM('active', 'restricted', 'closed') NOT NULL DEFAULT 'active',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (customer_id),
    UNIQUE KEY uq_bank_customer_reference (bank_id, customer_reference),
    KEY idx_bank_customer_email (bank_id, email),
    KEY idx_bank_customer_phone (bank_id, phone_number),
    CONSTRAINT fk_bank_customers_bank FOREIGN KEY (bank_id) REFERENCES simulated_banks (bank_id)
        ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE = InnoDB;

CREATE TABLE IF NOT EXISTS simulated_bank_accounts (
    account_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    bank_id INT UNSIGNED NOT NULL,
    customer_id INT UNSIGNED NOT NULL,
    account_number VARCHAR(34) NOT NULL,
    account_type ENUM('savings', 'current') NOT NULL DEFAULT 'savings',
    balance DECIMAL(12,2) NOT NULL DEFAULT 0.00,
    currency CHAR(3) NOT NULL DEFAULT 'SGD',
    status ENUM('active', 'frozen', 'closed') NOT NULL DEFAULT 'active',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (account_id),
    UNIQUE KEY uq_bank_accounts_number (account_number),
    KEY idx_bank_accounts_customer (customer_id),
    CONSTRAINT fk_bank_accounts_bank FOREIGN KEY (bank_id) REFERENCES simulated_banks (bank_id)
        ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_bank_accounts_customer FOREIGN KEY (customer_id) REFERENCES simulated_bank_customers (customer_id)
        ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE = InnoDB;

CREATE TABLE IF NOT EXISTS bank_authorisations (
    authorisation_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    bank_id INT UNSIGNED NOT NULL,
    account_id INT UNSIGNED NULL,
    transaction_ref VARCHAR(64) NOT NULL,
    idempotency_key VARCHAR(64) NOT NULL,
    amount DECIMAL(12,2) NOT NULL,
    currency CHAR(3) NOT NULL DEFAULT 'SGD',
    decision ENUM('approved', 'declined', 'error') NOT NULL,
    decline_reason VARCHAR(100) NULL,
    signature VARCHAR(64) NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (authorisation_id),
    UNIQUE KEY uq_bank_auth_idempotency (idempotency_key),
    KEY idx_bank_auth_txn_ref (transaction_ref),
    CONSTRAINT fk_bank_auth_bank FOREIGN KEY (bank_id) REFERENCES simulated_banks (bank_id)
        ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_bank_auth_account FOREIGN KEY (account_id) REFERENCES simulated_bank_accounts (account_id)
        ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE = InnoDB;
