"""Regression tests for merchant payment-intent input validation."""

import os
import sys
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from werkzeug.security import generate_password_hash


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["SECRET_KEY"] = "payment-intent-validation-test-secret"

from app import create_app  # noqa: E402
from database import db  # noqa: E402
from entity.merchant import Merchant  # noqa: E402
from entity.merchant_api_key import MerchantAPIKey  # noqa: E402
from entity.transaction import Transaction  # noqa: E402
from entity.user import User  # noqa: E402


class PaymentIntentValidationTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()

        merchant_user = User(
            email="merchant@intent-validation.test",
            password_hash="unused",
            account_status="active",
            role="merchant",
        )
        db.session.add(merchant_user)
        db.session.flush()
        db.session.add_all(
            [
                Merchant(
                    user_id=merchant_user.user_id,
                    uen="INTENT-VALIDATION-TEST",
                    business_name="Intent Validation Merchant",
                    business_type="test",
                ),
                MerchantAPIKey(
                    merchant_id=merchant_user.user_id,
                    client_id="intent-validation-client",
                    client_secret_hash=generate_password_hash(
                        "intent-validation-secret"
                    ),
                    scopes=["payments:write"],
                    status="active",
                    expiry_time=datetime.now(UTC).replace(tzinfo=None)
                    + timedelta(days=1),
                ),
            ]
        )
        db.session.commit()
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.context.pop()

    def _headers(self, suffix: str) -> dict[str, str]:
        return {
            "X-Client-ID": "intent-validation-client",
            "X-Client-Secret": "intent-validation-secret",
            "Idempotency-Key": f"intent-validation-{suffix}",
        }

    def test_null_missing_and_blank_order_references_are_rejected(self):
        invalid_references = (None, "", "   ")

        for index, order_reference in enumerate(invalid_references):
            with self.subTest(order_reference=order_reference):
                response = self.client.post(
                    "/api/v1/payment-intents",
                    json={
                        "order_reference": order_reference,
                        "amount": "10.00",
                        "currency": "SGD",
                    },
                    headers=self._headers(f"reference-{index}"),
                )

                self.assertEqual(response.status_code, 400)
                self.assertEqual(
                    response.get_json()["error"], "invalid_order_reference"
                )

        missing = self.client.post(
            "/api/v1/payment-intents",
            json={"amount": "10.00", "currency": "SGD"},
            headers=self._headers("reference-missing"),
        )
        self.assertEqual(missing.status_code, 400)
        self.assertEqual(missing.get_json()["error"], "invalid_order_reference")
        self.assertEqual(db.session.query(Transaction).count(), 0)

    def test_non_finite_amounts_are_rejected_without_creating_an_intent(self):
        for index, amount in enumerate(("NaN", "Infinity", "-Infinity")):
            with self.subTest(amount=amount):
                response = self.client.post(
                    "/api/v1/payment-intents",
                    json={
                        "order_reference": f"ORDER-{index}",
                        "amount": amount,
                        "currency": "SGD",
                    },
                    headers=self._headers(f"amount-{index}"),
                )

                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.get_json()["error"], "invalid_amount")

        self.assertEqual(db.session.query(Transaction).count(), 0)


if __name__ == "__main__":
    unittest.main()
