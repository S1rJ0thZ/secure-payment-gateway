"""Remove test merchants 3-7 and retire the merchants.poc column.

Run without arguments for a read-only preview. Pass ``--apply`` to perform the
cleanup against the VeloraGate MySQL database configured in ``veloragate/.env``.
The fixed allow-list and role checks prevent this script from being reused to
delete arbitrary users accidentally.
"""

import argparse
import importlib.util
from collections import defaultdict
from pathlib import Path

from sqlalchemy import bindparam, create_engine, inspect, text


ROOT = Path(__file__).resolve().parents[1]
TARGET_USER_IDS = (3, 4, 5, 6, 7)


def _database_config():
    spec = importlib.util.spec_from_file_location(
        "gateway_db_config_for_test_merchant_cleanup", ROOT / "veloragate/database.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _ids_statement(sql: str):
    return text(sql).bindparams(bindparam("target_ids", expanding=True))


def _target_accounts(conn):
    return conn.execute(
        _ids_statement("""
            SELECT u.user_id, u.role, m.uen, m.business_name
            FROM users AS u
            LEFT JOIN merchants AS m ON m.user_id = u.user_id
            WHERE u.user_id IN :target_ids
            ORDER BY u.user_id
        """),
        {"target_ids": TARGET_USER_IDS},
    ).mappings().all()


def _validate_targets(accounts) -> None:
    invalid = [
        row["user_id"]
        for row in accounts
        if row["role"] != "merchant" or row["uen"] is None
    ]
    if invalid:
        raise RuntimeError(
            "Refusing cleanup because these target IDs are not complete merchant "
            f"accounts: {invalid}"
        )


def _count_for_ids(conn, table: str, column: str) -> int:
    return conn.execute(
        _ids_statement(
            f"SELECT COUNT(*) FROM `{table}` WHERE `{column}` IN :target_ids"
        ),
        {"target_ids": TARGET_USER_IDS},
    ).scalar_one()


def _transaction_delete_order(conn):
    rows = conn.execute(
        _ids_statement("""
            SELECT transaction_ref, parent_transaction_ref
            FROM transactions
            WHERE merchant_id IN :target_ids
        """),
        {"target_ids": TARGET_USER_IDS},
    ).mappings().all()
    target_refs = {row["transaction_ref"] for row in rows}
    if not target_refs:
        return []

    external_children = conn.execute(
        text("""
            SELECT child.transaction_ref
            FROM transactions AS child
            JOIN transactions AS parent
              ON parent.transaction_ref = child.parent_transaction_ref
            WHERE parent.merchant_id IN :target_ids
              AND child.merchant_id NOT IN :target_ids
            LIMIT 1
        """).bindparams(bindparam("target_ids", expanding=True)),
        {"target_ids": TARGET_USER_IDS},
    ).scalar_one_or_none()
    if external_children is not None:
        raise RuntimeError(
            "Refusing cleanup because a transaction owned by another merchant "
            "depends on a target merchant transaction."
        )

    children = defaultdict(list)
    for row in rows:
        parent_ref = row["parent_transaction_ref"]
        if parent_ref in target_refs:
            children[parent_ref].append(row["transaction_ref"])

    ordered = []
    visiting = set()
    visited = set()

    def visit(transaction_ref):
        if transaction_ref in visiting:
            raise RuntimeError("Cycle detected in target transaction relationships.")
        if transaction_ref in visited:
            return
        visiting.add(transaction_ref)
        for child_ref in children[transaction_ref]:
            visit(child_ref)
        visiting.remove(transaction_ref)
        visited.add(transaction_ref)
        ordered.append(transaction_ref)

    for transaction_ref in target_refs:
        visit(transaction_ref)
    return ordered


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    config = _database_config()
    uri = config._database_uri()
    engine = create_engine(uri, **config._engine_options(uri))
    try:
        if engine.dialect.name != "mysql":
            raise RuntimeError("This cleanup targets the gateway MySQL database only.")

        table_names = set(inspect(engine).get_table_names())
        with engine.connect() as conn:
            database = conn.execute(text("SELECT DATABASE()" )).scalar_one()
            accounts = _target_accounts(conn)
            _validate_targets(accounts)
            print(f"Database: {database}")
            print("Target merchant accounts:")
            if accounts:
                for row in accounts:
                    print(
                        f"  user_id={row['user_id']}, UEN={row['uen']}, "
                        f"business={row['business_name']}"
                    )
            else:
                print("  none (already removed)")

            dependency_specs = (
                ("transactions", "merchant_id"),
                ("merchant_api_keys", "merchant_id"),
                ("merchant_bank_accounts", "merchant_id"),
                ("otp", "user_id"),
            )
            for table, column in dependency_specs:
                if table in table_names:
                    print(f"Dependent {table}: {_count_for_ids(conn, table, column)}")

        poc_column = next(
            (
                column
                for column in inspect(engine).get_columns("merchants")
                if column["name"] == "poc"
            ),
            None,
        )
        print("merchants.poc:", "present" if poc_column else "already removed")
        if not args.apply:
            print("Preview only; rerun with --apply to make these changes.")
            return

        with engine.begin() as conn:
            accounts = _target_accounts(conn)
            _validate_targets(accounts)
            transaction_refs = (
                _transaction_delete_order(conn) if "transactions" in table_names else []
            )
            for transaction_ref in transaction_refs:
                conn.execute(
                    text("DELETE FROM transactions WHERE transaction_ref = :ref"),
                    {"ref": transaction_ref},
                )
            if "otp" in table_names:
                conn.execute(
                    _ids_statement("DELETE FROM otp WHERE user_id IN :target_ids"),
                    {"target_ids": TARGET_USER_IDS},
                )
            deleted_users = conn.execute(
                _ids_statement("DELETE FROM users WHERE user_id IN :target_ids"),
                {"target_ids": TARGET_USER_IDS},
            ).rowcount

        if poc_column is not None:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE merchants DROP COLUMN poc"))

        remaining_column_names = {
            column["name"] for column in inspect(engine).get_columns("merchants")
        }
        with engine.connect() as conn:
            remaining_users = conn.execute(
                _ids_statement("SELECT COUNT(*) FROM users WHERE user_id IN :target_ids"),
                {"target_ids": TARGET_USER_IDS},
            ).scalar_one()
            remaining_merchants = conn.execute(
                _ids_statement(
                    "SELECT COUNT(*) FROM merchants WHERE user_id IN :target_ids"
                ),
                {"target_ids": TARGET_USER_IDS},
            ).scalar_one()

        if remaining_users or remaining_merchants or "poc" in remaining_column_names:
            raise RuntimeError("Cleanup verification failed.")
        print(
            f"Cleanup complete; deleted {deleted_users} user account(s) and "
            f"{len(transaction_refs)} transaction(s)."
        )
        print("Verified user IDs 3-7 are absent and merchants.poc is removed.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
