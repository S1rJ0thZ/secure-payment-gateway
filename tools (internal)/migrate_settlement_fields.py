"""Add settlement metadata to the configured gateway MySQL transactions table.

Run without arguments to inspect, or with --apply to add missing columns.
Existing records and authorisation statuses are preserved. No settlement occurs.
"""

import argparse
import importlib.util
from pathlib import Path

from sqlalchemy import DateTime, Enum, Integer, String, create_engine, inspect, text


ROOT = Path(__file__).resolve().parents[1]
COLUMNS = {
    "settlement_status": "ENUM('not_started', 'pending', 'settled', 'failed') NOT NULL DEFAULT 'not_started'",
    "settlement_ref": "VARCHAR(100) NULL",
    "settled_at": "DATETIME NULL",
    "settlement_failure_code": "VARCHAR(100) NULL",
    "merchant_bank_account_id": "INT UNSIGNED NULL",
}


def validate_existing(columns):
    for name in COLUMNS.keys() & columns.keys():
        column = columns[name]
        datatype = column["type"]
        if name == "settlement_status":
            valid = (isinstance(datatype, Enum)
                     and datatype.enums == ["not_started", "pending", "settled", "failed"]
                     and not column["nullable"]
                     and str(column["default"]).strip("'") == "not_started")
        elif name == "settled_at":
            valid = isinstance(datatype, DateTime) and column["nullable"]
        elif name == "merchant_bank_account_id":
            valid = isinstance(datatype, Integer) and column["nullable"]
        else:
            valid = isinstance(datatype, String) and datatype.length == 100 and column["nullable"]
        if not valid:
            raise RuntimeError(f"Existing {name} has an unexpected definition; no existing column will be replaced.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location("gateway_db_config", ROOT / "veloragate/database.py")
    config = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(config)
    uri = config._database_uri()
    options = config._engine_options(uri)
    engine = create_engine(uri, **options)
    try:
        if engine.dialect.name != "mysql":
            raise RuntimeError("This migration targets the gateway MySQL database only.")
        with engine.connect() as conn:
            database = conn.execute(text("SELECT DATABASE()")).scalar_one()
            schema = inspect(conn)
            columns = {column["name"]: column for column in schema.get_columns("transactions")}
            validate_existing(columns)
            before = dict(conn.execute(text("SELECT status, COUNT(*) FROM transactions GROUP BY status")).all())
            foreign_keys = conn.execute(text("""SELECT TABLE_NAME, COLUMN_NAME
                FROM information_schema.KEY_COLUMN_USAGE
                WHERE REFERENCED_TABLE_SCHEMA = DATABASE()
                AND REFERENCED_TABLE_NAME = 'transactions'""")).all()
            missing = [name for name in COLUMNS if name not in columns]
            print(f"Database: {database}; transactions: {sum(before.values())}")
            print("References to transactions:", ", ".join(f"{table}.{column}" for table, column in foreign_keys) or "none")
            print("Missing settlement columns:", ", ".join(missing) or "none")
            if not args.apply:
                return
            if missing:
                # MySQL DDL commits implicitly. One additive ALTER also makes a
                # partially completed prior run safe to resume by column name.
                statement = "ALTER TABLE transactions " + ", ".join(
                    f"ADD COLUMN {name} {COLUMNS[name]}" for name in missing
                )
                conn.execute(text(statement))
                conn.commit()
            foreign_keys = inspect(conn).get_foreign_keys("transactions")
            has_settlement_account_fk = any(
                "merchant_bank_account_id" in key["constrained_columns"] for key in foreign_keys
            )
            if not has_settlement_account_fk:
                conn.execute(text("""ALTER TABLE transactions
                    ADD CONSTRAINT fk_transactions_settlement_account
                    FOREIGN KEY (merchant_bank_account_id)
                    REFERENCES merchant_bank_accounts(merchant_bank_account_id)
                    ON DELETE RESTRICT ON UPDATE CASCADE"""))
                conn.commit()
            schema = inspect(conn)
            final = {column["name"]: column for column in schema.get_columns("transactions")}
            validate_existing(final)
            if not COLUMNS.keys() <= final.keys():
                raise RuntimeError("Settlement column verification failed.")
            after = dict(conn.execute(text("SELECT status, COUNT(*) FROM transactions GROUP BY status")).all())
            print("Authorisation status counts unchanged:", before == after)
            for name in COLUMNS:
                print(f"Verified {name}: {final[name]['type']}, nullable={final[name]['nullable']}, default={final[name]['default']}")
            summary = conn.execute(text("SELECT settlement_status, COUNT(*) FROM transactions GROUP BY settlement_status")).all()
            print("Settlement status counts:", dict(summary))
            print("Migration complete. No transaction records were deleted.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
