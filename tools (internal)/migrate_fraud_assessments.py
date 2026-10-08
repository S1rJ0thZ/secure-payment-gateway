"""Create the append-only fraud_assessments table.

Run without arguments for a read-only preview. Pass ``--apply`` to create and
verify the table in the configured VeloraGate MySQL database.
"""

import argparse
import importlib.util
from pathlib import Path

from sqlalchemy import create_engine, inspect, text


ROOT = Path(__file__).resolve().parents[1]
EXPECTED_COLUMNS = {
    "assessment_id",
    "transaction_ref",
    "risk_score",
    "decision",
    "model_name",
    "model_version",
    "otp_threshold",
    "review_threshold",
    "feature_snapshot",
    "assessed_at",
}


def _database_config():
    spec = importlib.util.spec_from_file_location(
        "gateway_db_config_for_fraud_assessments", ROOT / "veloragate/database.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _verify_table(engine) -> int:
    schema = inspect(engine)
    columns = {column["name"] for column in schema.get_columns("fraud_assessments")}
    missing = EXPECTED_COLUMNS - columns
    if missing:
        raise RuntimeError(
            "fraud_assessments is missing columns: " + ", ".join(sorted(missing))
        )
    foreign_keys = schema.get_foreign_keys("fraud_assessments")
    has_transaction_fk = any(
        key["referred_table"] == "transactions"
        and key["constrained_columns"] == ["transaction_ref"]
        and key["referred_columns"] == ["transaction_ref"]
        for key in foreign_keys
    )
    if not has_transaction_fk:
        raise RuntimeError("fraud_assessments has no transaction foreign key.")
    with engine.connect() as conn:
        return conn.execute(text("SELECT COUNT(*) FROM fraud_assessments")).scalar_one()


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

        table_exists = "fraud_assessments" in inspect(engine).get_table_names()
        with engine.connect() as conn:
            database = conn.execute(text("SELECT DATABASE()" )).scalar_one()
        print(f"Database: {database}")
        print("fraud_assessments:", "present" if table_exists else "missing")
        if table_exists:
            print(f"Existing assessments: {_verify_table(engine)}")
        if not args.apply:
            print("Preview only; rerun with --apply to make these changes.")
            return

        if not table_exists:
            with engine.begin() as conn:
                conn.execute(text("""
                    CREATE TABLE fraud_assessments (
                        assessment_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
                        transaction_ref VARCHAR(64) NOT NULL,
                        risk_score DOUBLE NOT NULL,
                        decision ENUM('allow', 'otp', 'review') NOT NULL,
                        model_name VARCHAR(100) NOT NULL,
                        model_version VARCHAR(64) NOT NULL,
                        otp_threshold DOUBLE NOT NULL,
                        review_threshold DOUBLE NOT NULL,
                        feature_snapshot JSON NOT NULL,
                        assessed_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        PRIMARY KEY (assessment_id),
                        KEY idx_fraud_assessments_transaction (transaction_ref),
                        KEY idx_fraud_assessments_decision (decision),
                        KEY idx_fraud_assessments_model_version (model_version),
                        KEY idx_fraud_assessments_assessed_at (assessed_at),
                        CONSTRAINT ck_fraud_assessments_risk_score
                            CHECK (risk_score >= 0 AND risk_score <= 1),
                        CONSTRAINT ck_fraud_assessments_thresholds
                            CHECK (otp_threshold >= 0
                                   AND otp_threshold <= review_threshold
                                   AND review_threshold <= 1),
                        CONSTRAINT fk_fraud_assessments_transaction
                            FOREIGN KEY (transaction_ref)
                            REFERENCES transactions(transaction_ref)
                            ON DELETE RESTRICT ON UPDATE CASCADE
                    ) ENGINE=InnoDB
                """))

        assessment_count = _verify_table(engine)
        print(
            "Migration complete; verified fraud_assessments with transaction FK."
        )
        print(f"Assessment records: {assessment_count}")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
