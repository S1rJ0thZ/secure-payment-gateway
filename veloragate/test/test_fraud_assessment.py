"""Verify fraud assessments persist their model decision and feature snapshot."""

import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from flask import Flask


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from database import db  # noqa: E402
from entity.customer import Customer  # noqa: F401, E402
from entity.fraud_assessment import FraudAssessment  # noqa: E402
from entity.merchant import Merchant  # noqa: E402
from entity.merchant_bank_account import MerchantBankAccount  # noqa: F401, E402
from entity.payment_method import PaymentMethod  # noqa: F401, E402
from entity.transaction import Transaction  # noqa: E402
from entity.user import User  # noqa: E402


class FraudAssessmentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = Flask("fraud-assessment-test")
        cls.app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            SQLALCHEMY_TRACK_MODIFICATIONS=False,
        )
        db.init_app(cls.app)

    def setUp(self):
        self.context = self.app.app_context()
        self.context.push()
        db.drop_all()
        db.create_all()

        merchant_user = User(
            email="fraud-assessment-merchant@example.test",
            password_hash="unused",
            account_status="active",
            role="merchant",
        )
        db.session.add(merchant_user)
        db.session.flush()
        db.session.add(Merchant(
            user_id=merchant_user.user_id,
            uen="TEST-FRAUD-ASSESSMENT",
            business_name="Fraud Assessment Merchant",
            business_type="shopping_net",
        ))
        transaction = Transaction(
            transaction_ref="TXN-FRAUD-ASSESSMENT",
            merchant_id=merchant_user.user_id,
            order_reference="ORDER-FRAUD-ASSESSMENT",
            amount="39.90",
            currency="SGD",
            transaction_type="payment",
            status="pending",
            idempotency_key="fraud-assessment-idempotency",
            checkout_expires_at=datetime.now() + timedelta(minutes=10),
        )
        db.session.add(transaction)
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.context.pop()

    def test_assessment_round_trips_with_transaction_foreign_key(self):
        snapshot = {
            "category": "shopping_net",
            "amt": 39.90,
            "hour": 14,
            "minute": 25,
            "second": 10,
            "day_of_week": 1,
            "month": 10,
            "age": 24,
            "seconds_since_previous_transaction": 300.0,
        }
        db.session.add(FraudAssessment(
            transaction_ref="TXN-FRAUD-ASSESSMENT",
            risk_score=0.62,
            decision="otp",
            model_name="XGBoost",
            model_version="fraud-v1",
            otp_threshold=0.5595164895057678,
            review_threshold=0.9684829711914062,
            feature_snapshot=snapshot,
        ))
        db.session.commit()

        saved = db.session.scalar(
            db.select(FraudAssessment).where(
                FraudAssessment.transaction_ref == "TXN-FRAUD-ASSESSMENT"
            )
        )
        self.assertIsNotNone(saved)
        self.assertEqual(saved.decision, "otp")
        self.assertAlmostEqual(saved.risk_score, 0.62)
        self.assertEqual(saved.model_name, "XGBoost")
        self.assertEqual(saved.feature_snapshot, snapshot)


if __name__ == "__main__":
    unittest.main()
