"""Add required customer birth dates without replacing existing values.

Run without arguments to inspect the configured VeloraGate database. Run with
``--apply`` to add the column, assign random adult birth dates to existing rows
that do not have one, and make the column required.
"""

import argparse
import importlib.util
import secrets
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import Date, create_engine, inspect, text


ROOT = Path(__file__).resolve().parents[1]


def _database_config():
    spec = importlib.util.spec_from_file_location(
        "gateway_db_config_for_customer_birth_dates", ROOT / "veloragate/database.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _years_ago(reference: date, years: int) -> date:
    try:
        return reference.replace(year=reference.year - years)
    except ValueError:
        return reference.replace(year=reference.year - years, day=28)


def _random_adult_birth_date() -> date:
    today = date.today()
    oldest = _years_ago(today, 70)
    youngest = _years_ago(today, 18)
    return oldest + timedelta(days=secrets.randbelow((youngest - oldest).days + 1))


def _column(engine):
    columns = {item["name"]: item for item in inspect(engine).get_columns("customers")}
    column = columns.get("date_of_birth")
    if column is not None and not isinstance(column["type"], Date):
        raise RuntimeError("Existing customers.date_of_birth is not a DATE column.")
    return column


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
        column = _column(engine)
        with engine.connect() as conn:
            database = conn.execute(text("SELECT DATABASE()" )).scalar_one()
            customer_count = conn.execute(text("SELECT COUNT(*) FROM customers")).scalar_one()
            missing_count = (
                customer_count
                if column is None
                else conn.execute(
                    text("SELECT COUNT(*) FROM customers WHERE date_of_birth IS NULL")
                ).scalar_one()
            )
            print(f"Database: {database}; customers: {customer_count}")
            print(
                "date_of_birth:",
                "missing" if column is None else
                f"present, nullable={column['nullable']}, empty rows={missing_count}",
            )
        if not args.apply:
            return

        if column is None:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE customers ADD COLUMN date_of_birth DATE NULL"))

        with engine.begin() as conn:
            missing_ids = conn.execute(
                text("SELECT user_id FROM customers WHERE date_of_birth IS NULL")
            ).scalars().all()
            for user_id in missing_ids:
                conn.execute(
                    text("""UPDATE customers SET date_of_birth = :date_of_birth
                        WHERE user_id = :user_id AND date_of_birth IS NULL"""),
                    {"date_of_birth": _random_adult_birth_date(), "user_id": user_id},
                )

        column = _column(engine)
        if column["nullable"]:
            with engine.begin() as conn:
                conn.execute(text(
                    "ALTER TABLE customers MODIFY COLUMN date_of_birth DATE NOT NULL"
                ))

        final = _column(engine)
        with engine.connect() as conn:
            missing_count = conn.execute(
                text("SELECT COUNT(*) FROM customers WHERE date_of_birth IS NULL")
            ).scalar_one()
            underage_count = conn.execute(text("""SELECT COUNT(*) FROM customers
                WHERE date_of_birth > DATE_SUB(CURDATE(), INTERVAL 18 YEAR)""")).scalar_one()
        if final is None or final["nullable"] or missing_count or underage_count:
            raise RuntimeError("Customer birth-date migration verification failed.")
        print(f"Migration complete; backfilled {len(missing_ids)} customer birth date(s).")
        print("Verified customers.date_of_birth as required DATE with adult values.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
