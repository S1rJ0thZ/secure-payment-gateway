"""Run the nightly fraud maintenance cycle.

This is the scheduled half of the fraud pipeline. Everything it does is
idempotent, so a missed night and a double run are both harmless.

    python "tools (internal)/fraud_nightly.py"              apply
    python "tools (internal)/fraud_nightly.py" --dry-run    inspect only
    python "tools (internal)/fraud_nightly.py" --json       machine readable

What one run does, in this order:

    1. refresh_merchant_baselines()    per merchant, keeps baselines current
    2. purge_expired_assessments()     destroys assessments past 180 days

Step 2 is the one with a legal obligation behind it, so it runs even if
step 1 fails.

No model is trained or rebuilt from here. The model is trained once,
offline, by machine_learning/src/fraud_detection.py against the public
dataset, and nothing in this job feeds back into it. What this job produces
is a current picture of merchant behaviour and a retention record.

Scheduling, as one cron entry:

    15 3 * * *  cd /path/to/FYP-main && .venv/bin/python "tools (internal)/fraud_nightly.py"

On Windows, the same command as a Task Scheduler task.
"""

import argparse
import json
import logging
import os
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


def build_app():
    """A minimal app context. No blueprints: this process serves no requests."""
    from flask import Flask

    from database import init_database

    app = Flask(__name__)
    init_database(app)

    # The purge writes one audit entry, and the audit log is hash-chained
    # with a key derived from SECRET_KEY. It must be the SAME key the web
    # application uses or verify_audit_chain() will report the chain as
    # tampered with.
    #
    # Taken from the environment only, never generated. app.py falls back to
    # secrets.token_hex(32) when SECRET_KEY is unset, which is a different
    # random value in every process: generating one here would guarantee a
    # mismatch. With no key the audit write fails cleanly instead, and the
    # purge still happens.
    secret_key = os.getenv("SECRET_KEY")
    if secret_key:
        app.config["SECRET_KEY"] = secret_key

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

    baselines = steps.get("baselines", {})
    print(f"  1. merchant baselines refreshed   {baselines.get('refreshed', 0)}")
    if baselines.get("insufficient_history"):
        print(f"       below {baselines.get('minimum_history')} settled payments  "
              f"{baselines['insufficient_history']} merchant(s); scoring on "
              f"absolute amounts for now")
    if baselines.get("failed"):
        print(f"       FAILED                       "
              f"{baselines['failed']} merchant(s), see the log")

    purged = steps.get("purged", {})
    if purged.get("error"):
        print("  2. identified rows destroyed      FAILED, see the log")
    else:
        print(f"  2. identified rows destroyed      {purged.get('deleted', 0)}")
        if purged.get("outcomes_deleted"):
            print(f"       outcomes destroyed with them "
                  f"{purged['outcomes_deleted']}")
        if purged.get("deleted"):
            print(f"       audit entry written           "
                  f"{'yes' if purged.get('audited') else 'NO - set SECRET_KEY'}")
        if purged.get("confirmed_fraud_destroyed"):
            # Not a fault. Worth printing because it is the cost of the
            # retention rule: these were confirmed fraud cases, and after
            # 180 days the gateway no longer holds the evidence.
            print(f"       of which confirmed fraud     "
                  f"{purged['confirmed_fraud_destroyed']} "
                  f"(past the {purged.get('retention_days')}-day limit)")

    after = steps.get("after", {})
    if after:
        print("\n  Holdings now")
        print(f"    identified assessments           "
              f"{after.get('identified_assessments_held')}")
        print(f"    outcomes recorded                "
              f"{after.get('outcomes_recorded')}")
        print(f"      of which confirmed fraud       "
              f"{after.get('confirmed_fraud_outcomes')}")
        print(f"    overdue for purge                "
              f"{after.get('overdue_for_purge')}")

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

    with app.app_context():
        report = learning.run_nightly_maintenance(
            window_days=arguments.window_days,
            dry_run=arguments.dry_run,
        )

    if arguments.json:
        print(json.dumps(report, indent=2, default=str))
    else:
        describe(report)

    # A non-zero exit is for a scheduler to notice.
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
