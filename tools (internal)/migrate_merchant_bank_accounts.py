"""Create VeloraGate's encrypted merchant settlement-account table.

Run without arguments to inspect, or with --apply to create the table and add
missing local vault keys. Existing merchant and transaction records are kept.
"""

import argparse
import importlib.util
import os
import secrets
from pathlib import Path

from cryptography.fernet import Fernet
from dotenv import load_dotenv, set_key
from sqlalchemy import create_engine, inspect, text


ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = ROOT / "veloragate/.env"

CREATE_TABLE = """
CREATE TABLE merchant_bank_accounts (
    merchant_bank_account_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    merchant_id INT UNSIGNED NOT NULL,
    bank_code VARCHAR(20) NOT NULL,
    encrypted_account_number TEXT NOT NULL,
    account_number_fingerprint CHAR(64) NOT NULL,
    last_four CHAR(4) NOT NULL,
    account_holder_name VARCHAR(150) NOT NULL,
    currency CHAR(3) NOT NULL DEFAULT 'SGD',
    status ENUM('verified', 'disabled') NOT NULL DEFAULT 'verified',
    is_default BOOLEAN NOT NULL DEFAULT TRUE,
    verified_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (merchant_bank_account_id),
    UNIQUE KEY uq_merchant_bank_account (merchant_id, bank_code, account_number_fingerprint),
    KEY idx_merchant_bank_accounts_merchant (merchant_id),
    CONSTRAINT fk_merchant_bank_accounts_merchant FOREIGN KEY (merchant_id)
        REFERENCES merchants(user_id) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB
"""

EXPECTED_COLUMNS = {
    "merchant_bank_account_id", "merchant_id", "bank_code",
    "encrypted_account_number", "account_number_fingerprint", "last_four",
    "account_holder_name", "currency", "status", "is_default", "verified_at",
    "created_at", "updated_at",
}


def database_config():
    spec = importlib.util.spec_from_file_location(
        "gateway_db_config_for_merchant_accounts", ROOT / "veloragate/database.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def ensure_local_keys():
    load_dotenv(ENV_PATH, override=True)
    added = []
    if not os.getenv("BANK_ACCOUNT_VAULT_KEY"):
        set_key(str(ENV_PATH), "BANK_ACCOUNT_VAULT_KEY", Fernet.generate_key().decode())
        added.append("BANK_ACCOUNT_VAULT_KEY")
    if not os.getenv("BANK_ACCOUNT_FINGERPRINT_KEY"):
        set_key(str(ENV_PATH), "BANK_ACCOUNT_FINGERPRINT_KEY", secrets.token_urlsafe(32))
        added.append("BANK_ACCOUNT_FINGERPRINT_KEY")
    print("Local vault keys:", "added " + ", ".join(added) if added else "already configured")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    config = database_config()
    uri = config._database_uri()
    engine = create_engine(uri, **config._engine_options(uri))
    try:
        with engine.connect() as conn:
            schema = inspect(conn)
            exists = schema.has_table("merchant_bank_accounts")
            print("Database:", conn.execute(text("SELECT DATABASE()" if engine.dialect.name == "mysql" else "SELECT 'sqlite'" )).scalar_one())
            print("merchant_bank_accounts:", "present" if exists else "missing")
            if not args.apply:
                return
            if engine.dialect.name != "mysql":
                raise RuntimeError("This migration targets the gateway MySQL database only.")
            if not exists:
                conn.execute(text(CREATE_TABLE))
                conn.commit()
            columns = {item["name"] for item in inspect(conn).get_columns("merchant_bank_accounts")}
            if columns != EXPECTED_COLUMNS:
                raise RuntimeError(f"Unexpected table columns: {sorted(columns)}")
            foreign_keys = inspect(conn).get_foreign_keys("merchant_bank_accounts")
            if not any(
                key.get("referred_table") == "merchants"
                and key.get("constrained_columns") == ["merchant_id"]
                for key in foreign_keys
            ):
                raise RuntimeError("Merchant foreign key verification failed.")
            count = conn.execute(text("SELECT COUNT(*) FROM merchant_bank_accounts")).scalar_one()
            print(f"Verified merchant_bank_accounts with {count} existing rows.")
        ensure_local_keys()
        print("Migration complete. Existing merchant and transaction records were preserved.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
