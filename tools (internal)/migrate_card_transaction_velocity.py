"""Add the card transaction-velocity fields used by fraud scoring.

Run without arguments for a read-only preview. Pass ``--apply`` to add
``customer_card_vault.last_transaction_at``, the calculated transaction gap,
and the opaque card token required to resume an OTP-challenged payment.
"""

import argparse
import importlib.util
from pathlib import Path

from sqlalchemy import create_engine, inspect, text


ROOT = Path(__file__).resolve().parents[1]


def _database_config():
    spec = importlib.util.spec_from_file_location(
        "gateway_db_config_for_card_velocity", ROOT / "veloragate/database.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _columns(engine, table: str) -> set[str]:
    return {column["name"] for column in inspect(engine).get_columns(table)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    config = _database_config()
    uri = config._database_uri()
    engine = create_engine(uri, **config._engine_options(uri))
    try:
        if engine.dialect.name != "mysql":
            raise RuntimeError("This migration targets the gateway MySQL database only.")

        with engine.connect() as conn:
            database = conn.execute(text("SELECT DATABASE()" )).scalar_one()
        vault_columns = _columns(engine, "customer_card_vault")
        transaction_columns = _columns(engine, "transactions")
        print(f"Database: {database}")
        print(
            "customer_card_vault.last_transaction_at:",
            "present" if "last_transaction_at" in vault_columns else "missing",
        )
        print(
            "transactions.seconds_since_previous_transaction:",
            "present"
            if "seconds_since_previous_transaction" in transaction_columns
            else "missing",
        )
        print(
            "transactions.card_token_id:",
            "present" if "card_token_id" in transaction_columns else "missing",
        )
        if not args.apply:
            print("Preview only; rerun with --apply to make these changes.")
            return

        if "last_transaction_at" not in vault_columns:
            with engine.begin() as conn:
                conn.execute(text(
                    "ALTER TABLE customer_card_vault "
                    "ADD COLUMN last_transaction_at DATETIME NULL AFTER created_at"
                ))
        if "seconds_since_previous_transaction" not in transaction_columns:
            with engine.begin() as conn:
                conn.execute(text(
                    "ALTER TABLE transactions ADD COLUMN "
                    "seconds_since_previous_transaction DOUBLE NULL "
                    "AFTER settlement_failure_code"
                ))
        if "card_token_id" not in transaction_columns:
            with engine.begin() as conn:
                conn.execute(text(
                    "ALTER TABLE transactions ADD COLUMN "
                    "card_token_id VARCHAR(64) NULL AFTER payment_method_id"
                ))

        foreign_keys = inspect(engine).get_foreign_keys("transactions")
        has_card_token_fk = any(
            key["constrained_columns"] == ["card_token_id"]
            and key["referred_table"] == "customer_card_vault"
            and key["referred_columns"] == ["token_id"]
            for key in foreign_keys
        )
        if not has_card_token_fk:
            with engine.begin() as conn:
                conn.execute(text("""
                    ALTER TABLE transactions
                    ADD CONSTRAINT fk_transactions_card_token
                    FOREIGN KEY (card_token_id)
                    REFERENCES customer_card_vault(token_id)
                    ON DELETE RESTRICT ON UPDATE CASCADE
                """))

        vault_columns = _columns(engine, "customer_card_vault")
        transaction_columns = _columns(engine, "transactions")
        if (
            "last_transaction_at" not in vault_columns
            or "seconds_since_previous_transaction" not in transaction_columns
            or "card_token_id" not in transaction_columns
        ):
            raise RuntimeError("Card transaction-velocity migration verification failed.")
        final_foreign_keys = inspect(engine).get_foreign_keys("transactions")
        if not any(
            key["constrained_columns"] == ["card_token_id"]
            and key["referred_table"] == "customer_card_vault"
            for key in final_foreign_keys
        ):
            raise RuntimeError("Transaction card-token foreign-key verification failed.")
        print("Migration complete; card velocity and OTP-resume fields are present.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
