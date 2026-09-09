-- ============================================================
-- VeloraGate FYP - Simulated Banks A/B/C
-- One SQL script to fully reset, create and populate all 3 bank schemas.
--
-- Demo API keys used by the bank services:
--   BANKA -> banka-demo-key
--   BANKB -> bankb-demo-key
--   BANKC -> bankc-demo-key
--
-- Run this whole file in MySQL Workbench/Aiven when you want a clean reset.
-- WARNING: this DROPS simulated_bank_a, simulated_bank_b and simulated_bank_c.
-- It does NOT touch veloragate, defaultdb or sys.
-- ============================================================

SET FOREIGN_KEY_CHECKS = 0;
DROP DATABASE IF EXISTS simulated_bank_a;
DROP DATABASE IF EXISTS simulated_bank_b;
DROP DATABASE IF EXISTS simulated_bank_c;
SET FOREIGN_KEY_CHECKS = 1;

-- ============================================================
-- BANK A
-- ============================================================
CREATE DATABASE simulated_bank_a
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;
USE simulated_bank_a;

CREATE TABLE simulated_bank_details (
    bank_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    bank_code VARCHAR(20) NOT NULL,
    bank_name VARCHAR(150) NOT NULL,
    api_key_hash VARCHAR(255) NOT NULL,
    status ENUM('active', 'inactive') NOT NULL DEFAULT 'active',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (bank_id),
    UNIQUE KEY uq_simulated_bank_details_code (bank_code)
) ENGINE=InnoDB;

CREATE TABLE simulated_bank_customers (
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
    CONSTRAINT fk_bank_customers_bank
        FOREIGN KEY (bank_id) REFERENCES simulated_bank_details(bank_id)
        ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB;

CREATE TABLE simulated_bank_accounts (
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
    CONSTRAINT fk_bank_accounts_bank
        FOREIGN KEY (bank_id) REFERENCES simulated_bank_details(bank_id)
        ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_bank_accounts_customer
        FOREIGN KEY (customer_id) REFERENCES simulated_bank_customers(customer_id)
        ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB;

CREATE TABLE bank_authorisations (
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
    CONSTRAINT fk_bank_auth_bank
        FOREIGN KEY (bank_id) REFERENCES simulated_bank_details(bank_id)
        ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_bank_auth_account
        FOREIGN KEY (account_id) REFERENCES simulated_bank_accounts(account_id)
        ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB;

INSERT INTO simulated_bank_details (bank_code, bank_name, api_key_hash, status)
VALUES (
    'BANKA',
    'Simulated Bank A',
    'scrypt:32768:8:1$sD2KCjVrwuCp2GA3$d5f4115df4decdec7de6a75db785121331944a4c7f7c58cfec2120e963c4dbe7e25037f4713d13a8acb8ae4a377ced4026d4560c5195f2a9638a82cf5f041742',
    'active'
);

INSERT INTO simulated_bank_customers
    (bank_id, customer_reference, full_name, email, phone_number, date_of_birth, status)
VALUES
    (1, 'A-CUST-000001', 'Alice Tan',       'alice.tan@banka.test',       '91234567', '1999-04-12', 'active'),
    (1, 'A-CUST-000002', 'Ryan Lim',        'ryan.lim@banka.test',        '92345678', '1998-08-23', 'active'),
    (1, 'A-CUST-000003', 'Sarah Ng',        'sarah.ng@banka.test',        '93456789', '2000-01-15', 'active'),
    (1, 'A-CUST-000004', 'Mohamed Irfan',   'irfan.mohamed@banka.test',   '94567890', '1997-11-03', 'active');

INSERT INTO simulated_bank_accounts
    (bank_id, customer_id, account_number, account_type, balance, currency, status)
VALUES
    (1, 1, 'A10000000001', 'savings', 1000.00, 'SGD', 'active'),
    (1, 2, 'A10000000002', 'savings',   50.00, 'SGD', 'active'),
    (1, 3, 'A10000000003', 'savings', 2500.00, 'SGD', 'frozen'),
    (1, 4, 'A10000000004', 'current',  800.00, 'USD', 'active');

-- ============================================================
-- BANK B
-- ============================================================
CREATE DATABASE simulated_bank_b
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;
USE simulated_bank_b;

CREATE TABLE simulated_bank_details (
    bank_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    bank_code VARCHAR(20) NOT NULL,
    bank_name VARCHAR(150) NOT NULL,
    api_key_hash VARCHAR(255) NOT NULL,
    status ENUM('active', 'inactive') NOT NULL DEFAULT 'active',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (bank_id),
    UNIQUE KEY uq_simulated_bank_details_code (bank_code)
) ENGINE=InnoDB;

CREATE TABLE simulated_bank_customers (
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
    CONSTRAINT fk_bank_customers_bank
        FOREIGN KEY (bank_id) REFERENCES simulated_bank_details(bank_id)
        ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB;

CREATE TABLE simulated_bank_accounts (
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
    CONSTRAINT fk_bank_accounts_bank
        FOREIGN KEY (bank_id) REFERENCES simulated_bank_details(bank_id)
        ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_bank_accounts_customer
        FOREIGN KEY (customer_id) REFERENCES simulated_bank_customers(customer_id)
        ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB;

CREATE TABLE bank_authorisations (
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
    CONSTRAINT fk_bank_auth_bank
        FOREIGN KEY (bank_id) REFERENCES simulated_bank_details(bank_id)
        ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_bank_auth_account
        FOREIGN KEY (account_id) REFERENCES simulated_bank_accounts(account_id)
        ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB;

INSERT INTO simulated_bank_details (bank_code, bank_name, api_key_hash, status)
VALUES (
    'BANKB',
    'Simulated Bank B',
    'scrypt:32768:8:1$cSMNzhcnrqjV0j6L$f17514b4749e15f70181a1e9a016ac45a87883f38d07eabc9749584dd2da07ddc23378e7a51fa1d426448febf7ae6fc81eb26ee3b0032845c6ff0de3288fb36a',
    'active'
);

INSERT INTO simulated_bank_customers
    (bank_id, customer_reference, full_name, email, phone_number, date_of_birth, status)
VALUES
    (1, 'B-CUST-000001', 'Marcus Lee',      'marcus.lee@bankb.test',      '81112222', '1996-06-18', 'active'),
    (1, 'B-CUST-000002', 'Chloe Wong',      'chloe.wong@bankb.test',      '82223333', '2001-02-09', 'active'),
    (1, 'B-CUST-000003', 'Daniel Goh',       'daniel.goh@bankb.test',       '83334444', '1995-12-30', 'active'),
    (1, 'B-CUST-000004', 'Alice Tan',        'alice.tan@bankb.test',        '91234567', '1999-04-12', 'active');

INSERT INTO simulated_bank_accounts
    (bank_id, customer_id, account_number, account_type, balance, currency, status)
VALUES
    (1, 1, 'B20000000001', 'savings', 1800.00, 'SGD', 'active'),
    (1, 2, 'B20000000002', 'savings',   25.00, 'SGD', 'active'),
    (1, 3, 'B20000000003', 'current', 3200.00, 'SGD', 'frozen'),
    (1, 4, 'B20000000004', 'savings',  600.00, 'USD', 'active');

-- ============================================================
-- BANK C
-- ============================================================
CREATE DATABASE simulated_bank_c
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;
USE simulated_bank_c;

CREATE TABLE simulated_bank_details (
    bank_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    bank_code VARCHAR(20) NOT NULL,
    bank_name VARCHAR(150) NOT NULL,
    api_key_hash VARCHAR(255) NOT NULL,
    status ENUM('active', 'inactive') NOT NULL DEFAULT 'active',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (bank_id),
    UNIQUE KEY uq_simulated_bank_details_code (bank_code)
) ENGINE=InnoDB;

CREATE TABLE simulated_bank_customers (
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
    CONSTRAINT fk_bank_customers_bank
        FOREIGN KEY (bank_id) REFERENCES simulated_bank_details(bank_id)
        ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB;

CREATE TABLE simulated_bank_accounts (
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
    CONSTRAINT fk_bank_accounts_bank
        FOREIGN KEY (bank_id) REFERENCES simulated_bank_details(bank_id)
        ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_bank_accounts_customer
        FOREIGN KEY (customer_id) REFERENCES simulated_bank_customers(customer_id)
        ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB;

CREATE TABLE bank_authorisations (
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
    CONSTRAINT fk_bank_auth_bank
        FOREIGN KEY (bank_id) REFERENCES simulated_bank_details(bank_id)
        ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_bank_auth_account
        FOREIGN KEY (account_id) REFERENCES simulated_bank_accounts(account_id)
        ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB;

INSERT INTO simulated_bank_details (bank_code, bank_name, api_key_hash, status)
VALUES (
    'BANKC',
    'Simulated Bank C',
    'scrypt:32768:8:1$2xOE6IR6RAdcjUrd$4ddb0baa090a2cee59b14d917fc92a2a9d58ea4efbb726082e07d575162db20e9b490b638512b8b38c291526acfabe5634b6ab22c869a7b13aa71767cfd0c76a',
    'active'
);

INSERT INTO simulated_bank_customers
    (bank_id, customer_reference, full_name, email, phone_number, date_of_birth, status)
VALUES
    (1, 'C-CUST-000001', 'Ethan Tan',       'ethan.tan@bankc.test',       '87776666', '1998-09-21', 'active'),
    (1, 'C-CUST-000002', 'Nur Aisyah',      'nur.aisyah@bankc.test',      '86665555', '2000-05-14', 'active'),
    (1, 'C-CUST-000003', 'Benjamin Koh',    'benjamin.koh@bankc.test',    '85554444', '1997-03-07', 'active'),
    (1, 'C-CUST-000004', 'Sarah Ng',        'sarah.ng@bankc.test',        '93456789', '2000-01-15', 'active');

INSERT INTO simulated_bank_accounts
    (bank_id, customer_id, account_number, account_type, balance, currency, status)
VALUES
    (1, 1, 'C30000000001', 'savings', 2200.00, 'SGD', 'active'),
    (1, 2, 'C30000000002', 'savings',   40.00, 'SGD', 'active'),
    (1, 3, 'C30000000003', 'current', 1500.00, 'SGD', 'frozen'),
    (1, 4, 'C30000000004', 'savings',  900.00, 'USD', 'active');

-- ============================================================
-- FINAL VERIFICATION
-- ============================================================
SELECT 'BANK A' AS bank, c.customer_reference, c.full_name,
       a.account_number, a.account_type, a.balance, a.currency, a.status
FROM simulated_bank_a.simulated_bank_customers c
JOIN simulated_bank_a.simulated_bank_accounts a ON a.customer_id = c.customer_id

UNION ALL

SELECT 'BANK B', c.customer_reference, c.full_name,
       a.account_number, a.account_type, a.balance, a.currency, a.status
FROM simulated_bank_b.simulated_bank_customers c
JOIN simulated_bank_b.simulated_bank_accounts a ON a.customer_id = c.customer_id

UNION ALL

SELECT 'BANK C', c.customer_reference, c.full_name,
       a.account_number, a.account_type, a.balance, a.currency, a.status
FROM simulated_bank_c.simulated_bank_customers c
JOIN simulated_bank_c.simulated_bank_accounts a ON a.customer_id = c.customer_id

ORDER BY bank, customer_reference;
