"""Remove redundant bank_id columns from the three single-bank databases.

Each service/database represents exactly one bank. The singleton bank_code becomes
the configuration table primary key; existing customers, accounts, balances,
card hashes, API credentials and authorisation history are preserved.
"""

import importlib.util
import re
from pathlib import Path

from sqlalchemy import inspect, text


ROOT = Path(__file__).resolve().parents[1]
IDENTIFIER = re.compile(r"^[A-Za-z0-9_]+$")
CHILD_TABLES = (
    "simulated_bank_customers",
    "simulated_bank_accounts",
    "bank_authorisations",
)


def quoted(name):
    if not IDENTIFIER.fullmatch(name):
        raise RuntimeError(f"Unsafe database identifier: {name!r}")
    return f"`{name}`"


def load_setup_module():
    path = ROOT / "tools (internal)/setup_card_network.py"
    spec = importlib.util.spec_from_file_location("card_network_setup_for_bank_id_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def snapshot(conn):
    details = conn.execute(text("""SELECT bank_code, bank_name, api_key_hash, status, created_at
        FROM simulated_bank_details ORDER BY bank_code""")).all()
    customers = conn.execute(text("""SELECT customer_id, customer_reference, full_name, email,
        phone_number, date_of_birth, status, created_at
        FROM simulated_bank_customers ORDER BY customer_id""")).all()
    accounts = conn.execute(text("""SELECT account_id, customer_id, account_number,
        card_number_hash, account_type, balance, currency, status, created_at
        FROM simulated_bank_accounts ORDER BY account_id""")).all()
    authorisations = conn.execute(text("""SELECT authorisation_id, account_id,
        transaction_ref, idempotency_key, amount, currency, decision,
        decline_reason, signature, created_at
        FROM bank_authorisations ORDER BY authorisation_id""")).all()
    return details, customers, accounts, authorisations


def drop_bank_foreign_keys_and_indexes(conn, table):
    schema = inspect(conn)
    for foreign_key in schema.get_foreign_keys(table):
        if "bank_id" in foreign_key.get("constrained_columns", ()):
            conn.execute(text(
                f"ALTER TABLE {quoted(table)} DROP FOREIGN KEY {quoted(foreign_key['name'])}"
            ))
    # Refresh after dropping foreign keys because MySQL can retain their indexes.
    schema = inspect(conn)
    for index in schema.get_indexes(table):
        if "bank_id" in index.get("column_names", ()):
            conn.execute(text(
                f"ALTER TABLE {quoted(table)} DROP INDEX {quoted(index['name'])}"
            ))


def add_customer_indexes(conn):
    indexes = {item["name"]: item for item in inspect(conn).get_indexes("simulated_bank_customers")}
    desired = {
        "uq_bank_customer_reference": ("UNIQUE", "customer_reference"),
        "idx_bank_customer_email": ("", "email"),
        "idx_bank_customer_phone": ("", "phone_number"),
    }
    for name, (unique, column) in desired.items():
        existing = indexes.get(name)
        if existing:
            if existing["column_names"] != [column] or bool(existing["unique"]) != bool(unique):
                raise RuntimeError(f"Unexpected retained index {name}; migration stopped.")
            continue
        conn.execute(text(
            f"ALTER TABLE simulated_bank_customers ADD {unique} INDEX {quoted(name)} ({quoted(column)})"
        ))


def migrate_one(setup, letter):
    expected_code = f"BANK{letter}"
    engine = setup.bank_engine(letter)
    try:
        with engine.connect() as conn:
            before = snapshot(conn)
            if len(before[0]) != 1 or before[0][0].bank_code != expected_code:
                raise RuntimeError(f"{expected_code}: database must contain exactly its own bank configuration row.")
            schema = inspect(conn)
            details_columns = {item["name"] for item in schema.get_columns("simulated_bank_details")}
            child_columns = {
                table: {item["name"] for item in schema.get_columns(table)}
                for table in CHILD_TABLES
            }
            any_bank_id = "bank_id" in details_columns or any(
                "bank_id" in columns for columns in child_columns.values()
            )
            if any_bank_id:
                singleton_id = None
                if "bank_id" in details_columns:
                    singleton_id = conn.execute(text(
                        "SELECT bank_id FROM simulated_bank_details WHERE bank_code=:code"
                    ), {"code": expected_code}).scalar_one()
                for table, columns in child_columns.items():
                    if "bank_id" in columns:
                        distinct = conn.execute(text(
                            f"SELECT DISTINCT bank_id FROM {quoted(table)}"
                        )).scalars().all()
                        if singleton_id is None or any(value != singleton_id for value in distinct):
                            raise RuntimeError(f"{expected_code}: {table} contains a foreign bank_id; no changes made.")

                for table, columns in child_columns.items():
                    if "bank_id" in columns:
                        drop_bank_foreign_keys_and_indexes(conn, table)
                        conn.execute(text(f"ALTER TABLE {quoted(table)} DROP COLUMN bank_id"))

                if "bank_id" in details_columns:
                    # AUTO_INCREMENT must be removed before its primary key.
                    conn.execute(text(
                        "ALTER TABLE simulated_bank_details MODIFY COLUMN bank_id INT UNSIGNED NOT NULL"
                    ))
                    conn.execute(text(
                        "ALTER TABLE simulated_bank_details "
                        "DROP PRIMARY KEY, DROP COLUMN bank_id, ADD PRIMARY KEY (bank_code)"
                    ))
                    indexes = {item["name"] for item in inspect(conn).get_indexes("simulated_bank_details")}
                    if "uq_simulated_bank_details_code" in indexes:
                        conn.execute(text(
                            "ALTER TABLE simulated_bank_details DROP INDEX uq_simulated_bank_details_code"
                        ))
                add_customer_indexes(conn)
                conn.commit()

            schema = inspect(conn)
            for table in ("simulated_bank_details",) + CHILD_TABLES:
                columns = {item["name"] for item in schema.get_columns(table)}
                if "bank_id" in columns:
                    raise RuntimeError(f"{expected_code}: bank_id still exists in {table}.")
            primary_key = schema.get_pk_constraint("simulated_bank_details").get("constrained_columns")
            if primary_key != ["bank_code"]:
                raise RuntimeError(f"{expected_code}: bank_code is not the configuration primary key.")
            after = snapshot(conn)
            if after != before:
                raise RuntimeError(f"{expected_code}: business data changed during migration.")
            print(
                f"{expected_code}: bank_id removed; {len(after[1])} customers, "
                f"{len(after[2])} accounts and {len(after[3])} authorisations preserved."
            )
    finally:
        engine.dispose()


def main():
    setup = load_setup_module()
    for letter in "ABC":
        migrate_one(setup, letter)


if __name__ == "__main__":
    main()
