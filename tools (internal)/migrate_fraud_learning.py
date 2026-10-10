"""Create the three tables the fraud model learns from.

Run without arguments for a read-only preview. Pass ``--apply`` to create
and verify the tables in the configured VeloraGate MySQL database.

    fraud_outcomes           what actually happened to an assessed payment
    fraud_training_rows      de-identified training examples, no subject
    merchant_fraud_profiles  per-merchant baselines and the embed token

This migration is additive. It never alters fraud_assessments, and it
creates nothing that already exists, so it is safe to re-run.
"""

import argparse
import importlib.util
from pathlib import Path

from sqlalchemy import create_engine, inspect, text


ROOT = Path(__file__).resolve().parents[1]

EXPECTED_COLUMNS = {
    "fraud_outcomes": {
        "outcome_id",
        "assessment_id",
        "label",
        "source",
        "reported_by_merchant_id",
        "recorded_at",
        "promoted_at",
    },
    "fraud_training_rows": {
        "row_id",
        "category",
        "amt",
        "hour",
        "minute",
        "second",
        "day_of_week",
        "month",
        "age_band",
        "seconds_since_previous_transaction",
        "amount_vs_merchant_median",
        "is_fraud",
        "label_confidence",
        "scored_by_model",
        "source_period",
        "created_at",
    },
    "merchant_fraud_profiles": {
        "merchant_id",
        "median_amount",
        "p95_amount",
        "transaction_count",
        "baselines_refreshed_at",
        "labels_submitted",
        "labels_rejected",
        "contributes_to_training",
        "embed_token",
        "embed_allowed_origin",
        "embed_enabled",
        "created_at",
    },
}

# (table, referred table, constrained column, referred column)
EXPECTED_FOREIGN_KEYS = (
    ("fraud_outcomes", "fraud_assessments", "assessment_id", "assessment_id"),
    ("merchant_fraud_profiles", "merchants", "merchant_id", "user_id"),
)

CREATE_STATEMENTS = {
    "fraud_outcomes": """
        CREATE TABLE fraud_outcomes (
            outcome_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
            assessment_id INT UNSIGNED NOT NULL,
            label ENUM('fraud', 'legitimate') NOT NULL,
            source ENUM('chargeback', 'admin_review', 'merchant_report',
                        'otp_passed', 'otp_abandoned', 'presumed_clean') NOT NULL,
            reported_by_merchant_id INT UNSIGNED NULL,
            recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            promoted_at DATETIME NULL,
            PRIMARY KEY (outcome_id),
            UNIQUE KEY uq_fraud_outcomes_assessment (assessment_id),
            KEY idx_fraud_outcomes_label (label),
            KEY idx_fraud_outcomes_merchant (reported_by_merchant_id),
            KEY idx_fraud_outcomes_promoted (promoted_at),
            KEY ix_fraud_outcomes_promotion (promoted_at, recorded_at),
            CONSTRAINT fk_fraud_outcomes_assessment
                FOREIGN KEY (assessment_id)
                REFERENCES fraud_assessments(assessment_id)
                ON DELETE CASCADE ON UPDATE CASCADE,
            CONSTRAINT fk_fraud_outcomes_merchant
                FOREIGN KEY (reported_by_merchant_id)
                REFERENCES merchants(user_id)
                ON DELETE SET NULL ON UPDATE CASCADE
        ) ENGINE=InnoDB
    """,
    # No foreign keys here, and that is the whole point. A key would be a
    # route back to an individual, which is exactly what this table must
    # not have. Identifiers are removed rather than hashed, because a hash
    # is still a key that anyone holding the original can recompute.
    "fraud_training_rows": """
        CREATE TABLE fraud_training_rows (
            row_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
            category VARCHAR(50) NOT NULL,
            amt DECIMAL(12, 2) NOT NULL,
            hour SMALLINT NOT NULL,
            minute SMALLINT NULL,
            second SMALLINT NULL,
            day_of_week SMALLINT NOT NULL,
            month SMALLINT NULL,
            age_band SMALLINT NULL,
            seconds_since_previous_transaction DOUBLE NULL,
            amount_vs_merchant_median DOUBLE NULL,
            is_fraud TINYINT(1) NOT NULL,
            label_confidence DOUBLE NOT NULL DEFAULT 1.0,
            scored_by_model VARCHAR(64) NULL,
            source_period VARCHAR(7) NULL,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (row_id),
            KEY idx_fraud_training_rows_category (category),
            KEY idx_fraud_training_rows_fraud (is_fraud),
            KEY idx_fraud_training_rows_period (source_period),
            KEY ix_fraud_training_pull (is_fraud, source_period),
            CONSTRAINT ck_fraud_training_rows_confidence
                CHECK (label_confidence > 0 AND label_confidence <= 1)
        ) ENGINE=InnoDB
    """,
    "merchant_fraud_profiles": """
        CREATE TABLE merchant_fraud_profiles (
            merchant_id INT UNSIGNED NOT NULL,
            median_amount DECIMAL(12, 2) NULL,
            p95_amount DECIMAL(12, 2) NULL,
            transaction_count INT UNSIGNED NOT NULL DEFAULT 0,
            baselines_refreshed_at DATETIME NULL,
            labels_submitted INT UNSIGNED NOT NULL DEFAULT 0,
            labels_rejected INT UNSIGNED NOT NULL DEFAULT 0,
            contributes_to_training TINYINT(1) NOT NULL DEFAULT 1,
            embed_token VARCHAR(64) NULL,
            embed_allowed_origin VARCHAR(255) NULL,
            embed_enabled TINYINT(1) NOT NULL DEFAULT 0,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (merchant_id),
            UNIQUE KEY uq_merchant_fraud_profiles_embed_token (embed_token),
            CONSTRAINT fk_merchant_fraud_profiles_merchant
                FOREIGN KEY (merchant_id)
                REFERENCES merchants(user_id)
                ON DELETE CASCADE ON UPDATE CASCADE
        ) ENGINE=InnoDB
    """,
}

# Created in this order: fraud_outcomes references fraud_assessments, which
# migrate_fraud_assessments.py must have created first.
CREATE_ORDER = ("fraud_outcomes", "fraud_training_rows", "merchant_fraud_profiles")


def _database_config():
    spec = importlib.util.spec_from_file_location(
        "gateway_db_config_for_fraud_learning", ROOT / "veloragate/database.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _verify_table(engine, table: str) -> int:
    schema = inspect(engine)
    columns = {column["name"] for column in schema.get_columns(table)}
    missing = EXPECTED_COLUMNS[table] - columns
    if missing:
        raise RuntimeError(
            f"{table} is missing columns: " + ", ".join(sorted(missing))
        )

    for name, referred, constrained, referred_column in EXPECTED_FOREIGN_KEYS:
        if name != table:
            continue
        present = any(
            key["referred_table"] == referred
            and key["constrained_columns"] == [constrained]
            and key["referred_columns"] == [referred_column]
            for key in schema.get_foreign_keys(table)
        )
        if not present:
            raise RuntimeError(
                f"{table} has no {referred} foreign key on {constrained}."
            )

    # The de-identified table must have no foreign keys at all. A key here
    # would reconnect a training row to a person, so this is verified
    # rather than assumed.
    if table == "fraud_training_rows" and schema.get_foreign_keys(table):
        raise RuntimeError(
            "fraud_training_rows has a foreign key. It must have none: a key "
            "is a route back to an individual, and this table must not have one."
        )

    with engine.connect() as conn:
        return conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    config = _database_config()
    uri = config._database_uri()
    engine = create_engine(uri, **config._engine_options(uri))
    try:
        if engine.dialect.name != "mysql":
            raise RuntimeError(
                "This migration targets the gateway MySQL database only."
            )

        existing = set(inspect(engine).get_table_names())
        with engine.connect() as conn:
            database = conn.execute(text("SELECT DATABASE()")).scalar_one()
        print(f"Database: {database}")

        if "fraud_assessments" not in existing:
            raise RuntimeError(
                "fraud_assessments does not exist. Run "
                "migrate_fraud_assessments.py --apply first; fraud_outcomes "
                "references it."
            )

        for table in CREATE_ORDER:
            present = table in existing
            print(f"{table}:", "present" if present else "missing")
            if present:
                print(f"  existing rows: {_verify_table(engine, table)}")

        if not args.apply:
            print("Preview only; rerun with --apply to make these changes.")
            return

        for table in CREATE_ORDER:
            if table not in existing:
                with engine.begin() as conn:
                    conn.execute(text(CREATE_STATEMENTS[table]))
                print(f"Created {table}")

        print("\nMigration complete; verified:")
        for table in CREATE_ORDER:
            print(f"  {table:24} {_verify_table(engine, table)} rows")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
