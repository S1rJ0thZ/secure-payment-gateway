"""Seed a demonstration database for the fraud detection pipeline.

The real pipeline runs on card scheme timings: an undisputed payment only
becomes a legitimate label after 120 days, and labels only reach the
training corpus after that. A payment made today therefore influences
nothing for months, so a freshly created database makes every step of the
nightly job honestly report zero. That looks like a broken system when it
is a correct one.

This script creates 18 months of backdated history so the real windows
apply and every stage has genuine work to do. The production constants are
never modified: nothing here shortens a retention period or moves a
threshold, so anything demonstrated afterwards is the real behaviour.

    python "tools (internal)/seed_fraud_demo.py" --database-url "sqlite:///demo.db"
    python "tools (internal)/seed_fraud_demo.py" --database-url "..." --wipe

SAFETY. --database-url is required and has no default. This script writes
fake merchants, customers and transactions, which would appear in the
merchant and admin screens as real payments, so it must never touch the
gateway's own database. It refuses to run against the URL configured in
veloragate/.env unless --i-know-this-is-not-production is passed.
"""

import argparse
import random
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GATEWAY = ROOT / "veloragate"
sys.path.insert(0, str(GATEWAY))

ENTITY_MODULES = (
    "user", "customer", "merchant", "admin",
    "payment_method", "transaction", "otp", "audit_log",
    "merchant_api_key", "merchant_bank_account", "customer_card_vault",
    "fraud_assessment", "fraud_learning",
)

# Business types must come from merchant_category_control, because
# score_payment rejects a category the model does not know.
DEMO_MERCHANTS = [
    ("Kopi Corner",          "food_dining",    38.0),
    ("Meridian Travel",      "travel",       2400.0),
    ("Orchard Mart",         "grocery_net",    85.0),
    ("Lumen Electronics",    "shopping_net",  260.0),
    ("Haven Wellness",       "health_fitness", 140.0),
]

DEMO_CUSTOMERS = [
    ("Siti Rahman",      date(1991, 4, 12)),
    ("Daniel Lim",       date(1978, 11, 3)),
    ("Priya Nair",       date(1996, 7, 22)),
    ("Marcus Tan",       date(1965, 2, 14)),
    ("Chloe Wong",       date(2001, 9, 30)),
    ("Arjun Mehta",      date(1984, 6, 8)),
]

MONTHS_OF_HISTORY = 18


def build_app(database_url: str):
    from flask import Flask

    from database import init_database

    app = Flask(__name__)
    app.config["SECRET_KEY"] = "seed-demo"
    init_database(app)

    from importlib import import_module
    for module in ENTITY_MODULES:
        import_module(f"entity.{module}")

    return app


def configured_production_url() -> str | None:
    """The URL the gateway itself would use, so we can refuse to touch it."""
    try:
        import database
        return database._database_uri()
    except Exception:
        return None


def naive_utc() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", required=True,
                        help="Throwaway database. Required; there is no default.")
    # 8,000 is not arbitrary. Roughly three quarters of seeded payments end
    # up promoted into the corpus, and retraining needs 5,000 rows plus 40
    # fraud cases before it will compare two models. 8,000 clears both with
    # margin; 6,000 lands at about 4,500 and retraining declines, which is
    # correct behaviour but a flat note to end a demonstration on.
    parser.add_argument("--payments", type=int, default=8000,
                        help="How many backdated payments to create (default 8000)")
    parser.add_argument("--fraud-rate", type=float, default=0.015,
                        help="Share of payments that turn out to be fraud (default 0.015)")
    parser.add_argument("--wipe", action="store_true",
                        help="Drop and recreate every table first")
    parser.add_argument("--seed", type=int, default=20261020,
                        help="Random seed, so a demo is reproducible")
    parser.add_argument("--i-know-this-is-not-production", action="store_true",
                        help="Override the production-URL safety check")
    arguments = parser.parse_args()

    production = configured_production_url()
    if (production and arguments.database_url.strip() == production.strip()
            and not getattr(arguments, "i_know_this_is_not_production")):
        print("Refusing to run: that is the gateway's own database URL.",
              file=sys.stderr)
        print("This script writes fake payments that would show up in your "
              "merchant and admin screens as real ones.", file=sys.stderr)
        return 1

    import os
    os.environ["DATABASE_URL"] = arguments.database_url

    app = build_app(arguments.database_url)

    from database import db
    from entity.customer import Customer
    from entity.fraud_assessment import FraudAssessment
    from entity.merchant import Merchant
    from entity.merchant_api_key import MerchantAPIKey
    from entity.transaction import Transaction
    from entity.user import User
    from werkzeug.security import generate_password_hash

    from control.fraud_model_control import FraudModelError, score_payment
    import control.fraud_learning_control as learning

    rng = random.Random(arguments.seed)

    with app.app_context():
        if arguments.wipe:
            db.drop_all()
        db.create_all()

        print(f"Database: {arguments.database_url}")
        print(f"Seeding {arguments.payments:,} payments over "
              f"{MONTHS_OF_HISTORY} months\n")

        # --- accounts ------------------------------------------------------
        # Users commit before merchants and customers, because those carry a
        # foreign key into users and a single flush can order them wrongly.
        existing = db.session.query(User).count()
        if existing:
            print(f"  {existing} users already present; adding payments only.")
            merchant_ids = [m.user_id for m in db.session.query(Merchant).all()]
            customer_ids = [c.user_id for c in db.session.query(Customer).all()]
        else:
            merchant_ids, customer_ids = [], []
            next_id = 1
            for name, business_type, _typical in DEMO_MERCHANTS:
                db.session.add(User(
                    user_id=next_id, email=f"merchant{next_id}@demo.test",
                    password_hash=generate_password_hash("demo"),
                    role="merchant", account_status="active"))
                merchant_ids.append(next_id)
                next_id += 1
            for name, _dob in DEMO_CUSTOMERS:
                db.session.add(User(
                    user_id=next_id, email=f"customer{next_id}@demo.test",
                    password_hash=generate_password_hash("demo"),
                    role="customer", account_status="active"))
                customer_ids.append(next_id)
                next_id += 1
            db.session.commit()

            for merchant_id, (name, business_type, _t) in zip(
                    merchant_ids, DEMO_MERCHANTS):
                db.session.add(Merchant(
                    user_id=merchant_id, uen=f"5312{merchant_id:04d}A",
                    business_name=name, business_type=business_type))
            for customer_id, (name, dob) in zip(customer_ids, DEMO_CUSTOMERS):
                db.session.add(Customer(
                    user_id=customer_id, full_name=name, date_of_birth=dob))
            db.session.commit()

            # One API key per merchant, so the merchant endpoints can be
            # demonstrated. The secret is printed; it is a demo credential.
            for merchant_id in merchant_ids:
                db.session.add(MerchantAPIKey(
                    merchant_id=merchant_id,
                    client_id=f"ci_demo_{merchant_id}",
                    client_secret_hash=generate_password_hash(
                        f"cs_demo_{merchant_id}"),
                    status="active", scopes=["payments:write"]))
            db.session.commit()
            print(f"  created {len(merchant_ids)} merchants, "
                  f"{len(customer_ids)} customers, "
                  f"{len(merchant_ids)} API keys")

        typical_by_merchant = {
            merchant_id: typical
            for merchant_id, (_n, _b, typical) in zip(merchant_ids, DEMO_MERCHANTS)
        }
        category_by_merchant = {
            m.user_id: m.business_type for m in db.session.query(Merchant).all()
        }

        # --- payments, assessments, outcomes -------------------------------
        now = naive_utc()
        oldest = now - timedelta(days=MONTHS_OF_HISTORY * 30)
        last_card_use: dict[int, datetime] = {}

        created = scored = labelled = 0
        decisions = {"allow": 0, "otp": 0, "review": 0}
        sources: dict[str, int] = {}
        failures = 0

        for index in range(arguments.payments):
            merchant_id = rng.choice(merchant_ids)
            customer_id = rng.choice(customer_ids)
            category = category_by_merchant[merchant_id]
            typical = typical_by_merchant.get(merchant_id, 100.0)

            # Spread across the window, oldest first, so the chronological
            # holdout in retrain.py is meaningful.
            offset = timedelta(
                days=index / arguments.payments * MONTHS_OF_HISTORY * 30,
                hours=rng.randint(0, 23), minutes=rng.randint(0, 59),
            )
            occurred = oldest + offset

            is_fraud = rng.random() < arguments.fraud_rate

            # Fraud is shaped where the model can see it: unusual size for
            # the merchant, odd hours, rapid reuse of the card.
            #
            # But the classes have to OVERLAP, or the data is a rule rather
            # than a distribution. A clean split trains a challenger to
            # PR-AUC 1.0, whose F1-optimal threshold then sits at 1.0 and
            # collapses the two decision bands into one. retrain.py's
            # viability check rejects that, correctly, and the demo ends on
            # a refusal caused by the seed rather than by the model.
            #
            # So some fraud is careful and looks ordinary, and some genuine
            # payments are unusual. That is also just true of real traffic,
            # and it is why no honest model scores 1.0 on it.
            stealthy_fraud = is_fraud and rng.random() < 0.25
            unusual_but_genuine = not is_fraud and rng.random() < 0.03

            if is_fraud and not stealthy_fraud:
                amount = round(typical * rng.uniform(3.0, 12.0), 2)
                hour = rng.choice([0, 1, 2, 3, 22, 23])
                gap = float(rng.choice([-1.0, 18.0, 45.0, 120.0]))
            elif unusual_but_genuine:
                # A real customer making a large purchase late at night.
                amount = round(typical * rng.uniform(2.5, 8.0), 2)
                hour = rng.choice([0, 1, 2, 23])
                gap = float(rng.choice([-1.0, 90.0, 300.0]))
            else:
                # Ordinary traffic, and the stealthy fraud hiding in it.
                amount = round(typical * rng.uniform(0.5, 1.8), 2)
                hour = rng.choice([9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20])
                gap = float(rng.choice([3600.0, 86400.0, 172800.0, 604800.0]))

            amount = max(1.0, min(amount, 99999.0))
            occurred = occurred.replace(hour=hour)

            reference = f"demo_{index:06d}"
            db.session.add(Transaction(
                transaction_ref=reference, merchant_id=merchant_id,
                customer_id=customer_id, order_reference=f"ORD-{index:06d}",
                amount=Decimal(str(amount)), currency="SGD",
                status="approved", idempotency_key=f"idem-{index:06d}",
                seconds_since_previous_transaction=gap,
                checkout_expires_at=occurred + timedelta(hours=1),
                created_at=occurred))
            db.session.commit()
            created += 1

            customer = db.session.get(Customer, customer_id)
            try:
                result = score_payment(
                    timestamp=occurred, category=category,
                    amount=Decimal(str(amount)),
                    customer_age=customer.age_on(occurred.date()),
                    seconds_since_previous_transaction=gap)
            except FraudModelError:
                failures += 1
                continue

            db.session.add(FraudAssessment(
                transaction_ref=reference, risk_score=result.risk_score,
                decision=result.decision, model_name=result.model_name,
                model_version=result.model_version,
                otp_threshold=result.otp_threshold,
                review_threshold=result.review_threshold,
                feature_snapshot=result.feature_snapshot,
                assessed_at=occurred))
            db.session.commit()
            scored += 1
            decisions[result.decision] = decisions.get(result.decision, 0) + 1
            last_card_use[customer_id] = occurred

            # An outcome, from the mix of sources the real system sees.
            # Silence is left unlabelled on purpose: mark_undisputed_as_clean()
            # in the nightly job is what turns that into a label, and the
            # demo should show it doing so.
            source = None
            if is_fraud:
                source = rng.choices(
                    ["chargeback", "admin_review", "merchant_report"],
                    weights=[6, 2, 2])[0]
                label = "fraud"
            elif result.decision == "otp" and rng.random() < 0.35:
                source, label = "otp_passed", "legitimate"

            if source:
                recorded = occurred + timedelta(days=rng.randint(3, 40))
                if recorded < now:
                    if learning.record_outcome(reference, label, source,
                                               merchant_id=merchant_id
                                               if source == "merchant_report"
                                               else None):
                        # Backdate so the promotion windows apply. The 7-day
                        # buffer on a confirmed outcome runs from when it was
                        # recorded, not when the payment happened.
                        from entity.fraud_learning import FraudOutcome
                        from sqlalchemy import select
                        assessment = learning.latest_assessment_for(reference)
                        outcome = db.session.scalar(
                            select(FraudOutcome).where(
                                FraudOutcome.assessment_id
                                == assessment.assessment_id))
                        outcome.recorded_at = recorded
                        db.session.commit()
                        labelled += 1
                        sources[source] = sources.get(source, 0) + 1

            if created % 500 == 0:
                print(f"  {created:>6,} payments  {scored:>6,} scored  "
                      f"{labelled:>5,} labelled")

        # --- baselines -----------------------------------------------------
        print()
        for merchant_id in merchant_ids:
            outcome = learning.refresh_merchant_baselines(merchant_id)
            merchant = db.session.get(Merchant, merchant_id)
            print(f"  {merchant.business_name:22} n={outcome['transaction_count']:>5}  "
                  "median="
                  f"{('$%.2f' % outcome['median_amount']) if outcome.get('median_amount') else 'n/a':>10}"
                  f"  usable={outcome['baselines_usable']}")

    # --- summary -----------------------------------------------------------
    print(f"\n{'=' * 68}")
    print("SEEDED")
    print(f"{'=' * 68}")
    print(f"  payments created      {created:,}")
    print(f"  assessments scored    {scored:,}" +
          (f"   ({failures} rejected by the model)" if failures else ""))
    print(f"  decisions             allow {decisions.get('allow', 0):,}  "
          f"otp {decisions.get('otp', 0):,}  review {decisions.get('review', 0):,}")
    print(f"  outcomes recorded     {labelled:,}")
    for source, count in sorted(sources.items(), key=lambda kv: -kv[1]):
        print(f"      {source:18} {count:,}")
    print("\n  Payments with no outcome are deliberate. The nightly job's")
    print("  mark_undisputed_as_clean() is what labels them, and the demo")
    print("  should show that happening.")

    url = arguments.database_url
    print(f"\n{'=' * 68}")
    print("NEXT, IN THIS ORDER")
    print(f"{'=' * 68}")
    print('  1. python "tools (internal)/fraud_nightly.py" --dry-run')
    print("       what is held, before anything moves")
    print('  2. python "tools (internal)/fraud_nightly.py"')
    print("       labels silence, refreshes baselines, promotes, purges")
    print(f'  3. python machine_learning/src/retrain.py --database-url "{url}" --dry-run')
    print("       champion versus challenger on the de-identified corpus")
    print("\n  Set DATABASE_URL for steps 1 and 2:")
    print(f'      $env:DATABASE_URL = "{url}"      # PowerShell')
    print(f'      export DATABASE_URL="{url}"      # bash')
    print("\n  Merchant API credentials for demonstrating the endpoints:")
    for merchant_id in range(1, len(DEMO_MERCHANTS) + 1):
        print(f"      X-Client-ID: ci_demo_{merchant_id}   "
              f"X-Client-Secret: cs_demo_{merchant_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
