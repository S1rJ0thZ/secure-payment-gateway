-- Gateway-owned payment tables for the hosted-card-checkout MVP.
-- Run this once after the existing user/customer/merchant tables exist.
-- This deliberately does not create fraud tables or fraud rules.

CREATE TABLE IF NOT EXISTS payment_methods (
    method_id    INT UNSIGNED NOT NULL AUTO_INCREMENT,
    method_code  VARCHAR(64)  NOT NULL,
    method_type  ENUM('credit_card', 'bank_transfer', 'ewallet') NOT NULL,
    provider_name VARCHAR(255) NOT NULL,
    api_endpoint VARCHAR(255) NOT NULL,
    adapter_key  VARCHAR(64) NOT NULL DEFAULT 'card',
    is_active    BOOLEAN NOT NULL DEFAULT TRUE,
    PRIMARY KEY (method_id),
    UNIQUE KEY uq_payment_methods_code (method_code)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS customer_card_vault (
    token_id        VARCHAR(64) NOT NULL,
    customer_id     INT UNSIGNED NOT NULL,
    encrypted_pan   TEXT NOT NULL,
    pan_fingerprint CHAR(64) NOT NULL,
    key_version     VARCHAR(32) NOT NULL DEFAULT 'v1',
    card_network    VARCHAR(20) NOT NULL,
    last_four_digits CHAR(4) NOT NULL,
    exp_month       SMALLINT NOT NULL,
    exp_year        SMALLINT NOT NULL,
    status          ENUM('active', 'disabled') NOT NULL DEFAULT 'active',
    created_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_transaction_at DATETIME NULL,
    PRIMARY KEY (token_id),
    UNIQUE KEY uq_vault_customer_pan (customer_id, pan_fingerprint),
    KEY idx_vault_customer (customer_id),
    KEY idx_vault_fingerprint (pan_fingerprint),
    CONSTRAINT fk_vault_customer FOREIGN KEY (customer_id) REFERENCES customers(user_id)
        ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS merchant_bank_accounts (
    merchant_bank_account_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    merchant_id               INT UNSIGNED NOT NULL,
    bank_code                 VARCHAR(20) NOT NULL,
    encrypted_account_number  TEXT NOT NULL,
    account_number_fingerprint CHAR(64) NOT NULL,
    last_four                 CHAR(4) NOT NULL,
    account_holder_name       VARCHAR(150) NOT NULL,
    currency                  CHAR(3) NOT NULL DEFAULT 'SGD',
    status                    ENUM('verified', 'disabled') NOT NULL DEFAULT 'verified',
    is_default                BOOLEAN NOT NULL DEFAULT TRUE,
    verified_at               DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_at                DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at                DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (merchant_bank_account_id),
    UNIQUE KEY uq_merchant_bank_account (merchant_id, bank_code, account_number_fingerprint),
    KEY idx_merchant_bank_accounts_merchant (merchant_id),
    CONSTRAINT fk_merchant_bank_accounts_merchant FOREIGN KEY (merchant_id)
        REFERENCES merchants(user_id) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS transactions (
    transaction_ref       VARCHAR(64) NOT NULL,
    merchant_id           INT UNSIGNED NOT NULL,
    customer_id           INT UNSIGNED NULL,
    payment_method_id     INT UNSIGNED NULL,
    card_token_id         VARCHAR(64) NULL,
    merchant_bank_account_id INT UNSIGNED NULL,
    parent_transaction_ref VARCHAR(64) NULL,
    order_reference       VARCHAR(128) NOT NULL,
    merchant_return_url   VARCHAR(2048) NULL,
    amount                DECIMAL(12,2) NOT NULL,
    currency              CHAR(3) NOT NULL,
    transaction_type      ENUM('payment', 'refund', 'chargeback') NOT NULL DEFAULT 'payment',
    status                ENUM('pending', 'requires_otp', 'processing', 'approved', 'declined', 'blocked', 'flagged', 'unknown', 'cancelled') NOT NULL DEFAULT 'pending',
    idempotency_key       VARCHAR(64) NOT NULL,
    checkout_expires_at   DATETIME NOT NULL,
    bank_authorisation_ref VARCHAR(100) NULL,
    failure_code          VARCHAR(100) NULL,
    settlement_status     ENUM('not_started', 'pending', 'settled', 'failed') NOT NULL DEFAULT 'not_started',
    settlement_ref        VARCHAR(100) NULL,
    settled_at            DATETIME NULL,
    settlement_failure_code VARCHAR(100) NULL,
    seconds_since_previous_transaction DOUBLE NULL,
    created_at            DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at            DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (transaction_ref),
    UNIQUE KEY uq_txn_merchant_idempotency (merchant_id, idempotency_key),
    KEY idx_transactions_merchant (merchant_id),
    KEY idx_transactions_customer (customer_id),
    KEY idx_transactions_card_token (card_token_id),
    KEY idx_transactions_status (status),
    CONSTRAINT fk_transactions_merchant FOREIGN KEY (merchant_id) REFERENCES merchants(user_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_transactions_customer FOREIGN KEY (customer_id) REFERENCES customers(user_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_transactions_method FOREIGN KEY (payment_method_id) REFERENCES payment_methods(method_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_transactions_card_token FOREIGN KEY (card_token_id) REFERENCES customer_card_vault(token_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_transactions_settlement_account FOREIGN KEY (merchant_bank_account_id)
        REFERENCES merchant_bank_accounts(merchant_bank_account_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_transactions_parent FOREIGN KEY (parent_transaction_ref) REFERENCES transactions(transaction_ref)
        ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS fraud_assessments (
    assessment_id   INT UNSIGNED NOT NULL AUTO_INCREMENT,
    transaction_ref VARCHAR(64) NOT NULL,
    risk_score      DOUBLE NOT NULL,
    decision        ENUM('allow', 'otp', 'review') NOT NULL,
    model_name      VARCHAR(100) NOT NULL,
    model_version   VARCHAR(64) NOT NULL,
    otp_threshold   DOUBLE NOT NULL,
    review_threshold DOUBLE NOT NULL,
    feature_snapshot JSON NOT NULL,
    assessed_at     DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (assessment_id),
    KEY idx_fraud_assessments_transaction (transaction_ref),
    KEY idx_fraud_assessments_decision (decision),
    KEY idx_fraud_assessments_model_version (model_version),
    KEY idx_fraud_assessments_assessed_at (assessed_at),
    CONSTRAINT ck_fraud_assessments_risk_score
        CHECK (risk_score >= 0 AND risk_score <= 1),
    CONSTRAINT ck_fraud_assessments_thresholds
        CHECK (otp_threshold >= 0 AND otp_threshold <= review_threshold
               AND review_threshold <= 1),
    CONSTRAINT fk_fraud_assessments_transaction
        FOREIGN KEY (transaction_ref) REFERENCES transactions(transaction_ref)
        ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB;

-- Method configuration belongs in the database; Python selects the reviewed
-- 'card' handler using adapter_key rather than executing database-provided code.
INSERT INTO payment_methods (method_code, method_type, provider_name, api_endpoint, adapter_key, is_active)
VALUES ('card', 'credit_card', 'Simulated Card Network', 'configured by BANK_API_URL', 'card', TRUE)
ON DUPLICATE KEY UPDATE
    provider_name = VALUES(provider_name),
    api_endpoint = VALUES(api_endpoint),
    adapter_key = VALUES(adapter_key),
    is_active = VALUES(is_active);
