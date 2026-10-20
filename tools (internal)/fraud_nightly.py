"""Run the nightly fraud maintenance cycle, and report whether to retrain.

This is the scheduled half of the fraud pipeline. Everything it does is
idempotent, so a missed night and a double run are both harmless.

    python "tools (internal)/fraud_nightly.py"              apply
    python "tools (internal)/fraud_nightly.py" --dry-run    inspect only
    python "tools (internal)/fraud_nightly.py" --json       machine readable

What one run does, in this order, because three of the four steps depend
on the one before it:

    1. mark_undisputed_as_clean()      silence becomes a legitimate label
    2. refresh_merchant_baselines()    per merchant, keeps baselines current
    3. promote_to_training_corpus()    identified rows -> de-identified rows
    4. purge_expired_assessments()     destroys the identified copy

Step 4 must follow step 3. Purging first would destroy labels the gateway
is entitled to keep in de-identified form, and they would not come back.

Retraining is NOT run from here. It is weekly rather than nightly, it is
expensive, and it reads only the de-identified corpus, so it belongs in
its own process:

    python machine_learning/src/retrain.py --database-url "$DATABASE_URL"

Scheduling, as two cron entries:

    15 3 * * *  cd /path/to/FYP-main && .venv/bin/python "tools (internal)/fraud_nightly.py"
    40 4 * * 0  cd /path/to/FYP-main && .venv/bin/python machine_learning/src/retrain.py --database-url "$DATABASE_URL"

On Windows, the same two commands as Task Scheduler tasks.
"""

import argparse
import json
import logging
import sys
from importlib import import_module
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GATEWAY = ROOT / "veloragate"

# The gateway package expects to be imported from its own directory, the
# way app.py is run.
sys.path.insert(0, str(GATEWAY))

# Every entity module, so the metadata is complete before the first query.
# A missing one does not fail loudly; it fails as an unresolved
# relationship much later.
ENTITY_MODULES = (
    "user", "customer", "merchant", "admin",
    "payment_method", "transaction", "otp", "audit_log",
    "merchant_api_key", "merchant_bank_account", "customer_card_vault",
    "fraud_assessment", "fraud_learning",
)

# Filled in from fraud_learning_control once the gateway is importable, so
# the two thresholds are never stated twice.
MINIMUM_CORPUS_FOR_RETRAINING = 0
MINIMUM_FRAUD_FOR_RETRAINING = 0


def build_app():
    """A minimal app context. No blueprints: this process serves no requests."""
    from flask import Flask

    from database import init_database

    app = Flask(__name__)
    init_database(app)

    for module in ENTITY_MODULES:
        import_module(f"entity.{module}")

    return app


def describe(report: dict) -> None:
    """Print the report the way an operator reading a log would want it."""
    steps = report.get("steps", {})

    print(f"Fraud maintenance  {report['started_at']}")

    if report.get("dry_run"):
        print("  DRY RUN. Nothing was changed.")
        for key, value in steps.get("before", {}).items():
            print(f"    {key:34} {value}")
        print(f"\n  {report.get('note', '')}")
        return

    print(f"  1. presumed-clean labels added    {steps.get('labelled_clean')}")

    baselines = steps.get("baselines", {})
    print(f"  2. merchant baselines refreshed   {baselines.get('refreshed', 0)}")
    if baselines.get("insufficient_history"):
        print(f"       below {baselines.get('minimum_history')} settled payments  "
              f"{baselines['insufficient_history']} merchant(s); scoring on "
              f"absolute amounts for now")
    if baselines.get("failed"):
        print(f"       FAILED                       "
              f"{baselines['failed']} merchant(s), see the log")

    promoted = steps.get("promoted", {})
    if promoted.get("error"):
        print("  3. promoted to training corpus    FAILED, see the log")
    else:
        print(f"  3. promoted to training corpus    "
              f"{promoted.get('promoted', 0)} of "
              f"{promoted.get('examined', 0)} examined")
        if promoted.get("confirmed_fast_tracked"):
            print(f"       of which confirmed outcomes  "
                  f"{promoted['confirmed_fast_tracked']} "
                  f"(chargeback or admin ruling, on the short path)")

    purged = steps.get("purged", {})
    if purged.get("error"):
        print("  4. identified rows destroyed      FAILED, see the log")
    else:
        print(f"  4. identified rows destroyed      {purged.get('deleted', 0)}")
        if purged.get("unpromoted_warning"):
            print(f"       WARNING                      "
                  f"{purged['unpromoted_warning']} labelled row(s) passed "
                  f"retention before promotion; those labels were lost")

    after = steps.get("after", {})
    if after:
        print("\n  Holdings now")
        print(f"    identified assessments           "
              f"{after.get('identified_assessments_held')}")
        print(f"    outcomes recorded                "
              f"{after.get('outcomes_recorded')}")
        print(f"    awaiting promotion               "
              f"{after.get('awaiting_promotion')}")
        print(f"    overdue for purge                "
              f"{after.get('overdue_for_purge')}")
        print(f"    de-identified training rows      "
              f"{after.get('deidentified_training_rows')}")
        print(f"      of which fraud                 "
              f"{after.get('deidentified_fraud_rows')}")

    print()
    rows = report.get("corpus_rows", 0)
    fraud = report.get("corpus_fraud_rows", 0)
    if report.get("ready_to_retrain"):
        print(f"  Corpus holds {rows} rows, {fraud} of them fraud. "
              f"Retraining is viable:")
        print('    python machine_learning/src/retrain.py '
              '--database-url "$DATABASE_URL"')
    else:
        # Say which gate is the blocker. "Not enough rows" and "not enough
        # fraud among the rows" need different amounts of patience.
        blocker = report.get("retrain_blocked_by")
        if blocker == "fraud_cases":
            print(f"  Corpus holds {rows} rows but only {fraud} fraud cases. "
                  f"Retraining needs {MINIMUM_FRAUD_FOR_RETRAINING}: its "
                  f"holdout is the most recent quarter of the corpus, and it "
                  f"refuses to compare two models on fewer than 10 fraud "
                  f"cases in there.")
        else:
            print(f"  Corpus holds {rows} rows, {fraud} of them fraud. "
                  f"Retraining needs {MINIMUM_CORPUS_FOR_RETRAINING} rows "
                  f"and {MINIMUM_FRAUD_FOR_RETRAINING} fraud cases; the "
                  f"bootstrap dataset carries the model until then.")

    print(f"\n  Finished in {report.get('duration_seconds')}s")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true",
                        help="Report current holdings and change nothing")
    parser.add_argument("--window-days", type=int, default=90,
                        help="How far back merchant baselines look (default 90)")
    parser.add_argument("--json", action="store_true",
                        help="Emit the raw report, for a monitoring agent")
    parser.add_argument("--quiet", action="store_true",
                        help="Suppress the library log output")
    arguments = parser.parse_args()

    logging.basicConfig(
        level=logging.ERROR if arguments.quiet else logging.INFO,
        format="%(levelname)s %(name)s %(message)s",
    )

    try:
        app = build_app()
    except RuntimeError as error:
        # The usual cause is a missing AIVEN_DB_PASSWORD or DATABASE_URL.
        print(f"Could not connect to the database: {error}", file=sys.stderr)
        return 1

    import control.fraud_learning_control as learning

    # describe() quotes these when it explains why retraining is waiting.
    global MINIMUM_CORPUS_FOR_RETRAINING, MINIMUM_FRAUD_FOR_RETRAINING
    MINIMUM_CORPUS_FOR_RETRAINING = learning.MINIMUM_CORPUS_FOR_RETRAINING
    MINIMUM_FRAUD_FOR_RETRAINING = learning.MINIMUM_FRAUD_FOR_RETRAINING

    with app.app_context():
        report = learning.run_nightly_maintenance(
            window_days=arguments.window_days,
            dry_run=arguments.dry_run,
        )

    if arguments.json:
        print(json.dumps(report, indent=2, default=str))
    else:
        describe(report)

    # A non-zero exit is for a scheduler to notice. A step that failed is
    # worth an alert; a corpus that is simply still small is not.
    failures = [
        name for name, value in report.get("steps", {}).items()
        if isinstance(value, dict) and value.get("error")
    ]
    if failures:
        print(f"\nSteps that failed: {', '.join(failures)}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
