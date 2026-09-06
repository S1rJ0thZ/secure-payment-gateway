"""Inspect, backfill and verify the audit-log HMAC chain."""

import argparse
import os
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from sqlalchemy import func, inspect, select, text

from app import app
from control.audit_log_control import backfill_audit_hashes, verify_audit_chain
from database import db
from entity.audit_log import AuditLog


def inspect_audit_table() -> bool:
    inspector = inspect(db.engine)
    database_name = db.engine.url.database
    column_details = {
        column["name"]: column for column in inspector.get_columns("audit_logs")
    }
    columns = set(column_details)
    required_columns = {"previous_hash", "entry_hash"}
    missing_columns = required_columns - columns

    if missing_columns:
        print(f"Database: {database_name}")
        print("Missing columns: " + ", ".join(sorted(missing_columns)))
        return False

    total = db.session.scalar(select(func.count()).select_from(AuditLog)) or 0
    unhashed = db.session.scalar(
        select(func.count())
        .select_from(AuditLog)
        .where(
            (AuditLog.previous_hash.is_(None))
            | (AuditLog.entry_hash.is_(None))
            | (AuditLog.entry_hash == "")
        )
    ) or 0

    print(f"Database: {database_name}")
    print(f"Audit records: {total}")
    print(f"Records missing hashes: {unhashed}")
    print("Required hash columns are present.")
    print(
        "Hash nullability: "
        + ", ".join(
            f"{name}={'NULL' if column_details[name]['nullable'] else 'NOT NULL'}"
            for name in sorted(required_columns)
        )
    )
    return True


def enforce_hash_columns_not_null() -> bool:
    if db.engine.dialect.name != "mysql":
        print("The NOT NULL migration currently supports MySQL only.")
        return False

    unhashed = db.session.scalar(
        select(func.count())
        .select_from(AuditLog)
        .where(
            (AuditLog.previous_hash.is_(None))
            | (AuditLog.entry_hash.is_(None))
            | (AuditLog.entry_hash == "")
        )
    ) or 0
    if unhashed:
        print("Cannot enforce NOT NULL while unhashed audit records remain.")
        return False

    db.session.execute(
        text(
            "ALTER TABLE audit_logs "
            "MODIFY COLUMN previous_hash CHAR(64) NOT NULL, "
            "MODIFY COLUMN entry_hash CHAR(64) NOT NULL"
        )
    )
    db.session.commit()
    print("Both audit hash columns are now NOT NULL.")
    return True


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Populate hashes for all current audit rows and verify the result.",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Recalculate the current chain without changing database rows.",
    )
    parser.add_argument(
        "--enforce-not-null",
        action="store_true",
        help="Require both populated hash columns at the database level.",
    )
    args = parser.parse_args()

    if not os.getenv("SECRET_KEY"):
        print(
            "SECRET_KEY must be set in .env before hashing audit records; "
            "an automatically generated temporary key cannot preserve the chain."
        )
        return 1

    with app.app_context():
        if not inspect_audit_table():
            return 1

        if args.verify:
            result = verify_audit_chain()
            print(result.message)
            return 0 if result.valid else 1

        if args.enforce_not_null:
            return 0 if enforce_hash_columns_not_null() else 1

        if not args.apply:
            print("Inspection only; no database rows were changed.")
            return 0

        result = backfill_audit_hashes()
        print(result.message)
        return 0 if result.valid else 1


if __name__ == "__main__":
    raise SystemExit(main())
