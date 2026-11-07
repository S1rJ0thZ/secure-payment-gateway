"""Administrator transaction monitoring query and rendering tests."""

import os
import sys
import unittest
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["SECRET_KEY"] = "admin-transaction-test-secret"

from app import create_app  # noqa: E402
from control.admin_transaction_control import list_admin_transactions  # noqa: E402
from database import db  # noqa: E402
from entity.admin import Admin  # noqa: E402
from entity.audit_log import AuditLog  # noqa: E402
from entity.customer import Customer  # noqa: E402
from entity.fraud_assessment import FraudAssessment  # noqa: E402
from entity.merchant import Merchant  # noqa: E402
from entity.payment_method import PaymentMethod  # noqa: E402
from entity.transaction import Transaction  # noqa: E402
from entity.user import User  # noqa: E402


class AdminTransactionTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        users = [
            User(email="admin@transactions.test", password_hash="unused", account_status="active", role="admin"),
            User(email="merchant-a@transactions.test", password_hash="unused", account_status="active", role="merchant"),
            User(email="merchant-b@transactions.test", password_hash="unused", account_status="active", role="merchant"),
            User(email="customer@transactions.test", password_hash="unused", account_status="active", role="customer"),
        ]
        db.session.add_all(users)
        db.session.flush()
        admin_user, merchant_a, merchant_b, customer_user = users
        db.session.add_all([
            Admin(user_id=admin_user.user_id, admin_name="Test Administrator", security_level="3"),
            Merchant(user_id=merchant_a.user_id, uen="ADMIN-TXN-1", business_name="Alpha Shop", business_type="test"),
            Merchant(user_id=merchant_b.user_id, uen="ADMIN-TXN-2", business_name="Beta Shop", business_type="test"),
            Customer(user_id=customer_user.user_id, full_name="Casey Customer", date_of_birth=date(1990, 1, 1)),
        ])
        method = PaymentMethod(method_code="admin-card", method_type="credit_card", provider_name="Card Network", api_endpoint="test", adapter_key="card", is_active=True)
        db.session.add(method)
        db.session.flush()
        now = datetime.now(UTC).replace(tzinfo=None)
        transactions = [
            Transaction(transaction_ref="TXN-ADMIN-OLDER", merchant_id=merchant_a.user_id, customer_id=customer_user.user_id, payment_method_id=method.method_id, order_reference="ORDER-ALPHA", amount=Decimal("8.00"), currency="SGD", transaction_type="payment", status="approved", idempotency_key="admin-idem-older", checkout_expires_at=now + timedelta(minutes=15), bank_authorisation_ref="BANKA:AUTH-1", settlement_status="settled", settlement_ref="SET-1", created_at=now - timedelta(days=1)),
            Transaction(transaction_ref="TXN-ADMIN-LATEST", merchant_id=merchant_b.user_id, customer_id=customer_user.user_id, payment_method_id=method.method_id, order_reference="ORDER-BETA", amount=Decimal("22.50"), currency="SGD", transaction_type="payment", status="flagged", idempotency_key="admin-idem-latest", checkout_expires_at=now + timedelta(minutes=15), failure_code="fraud_review", settlement_status="not_started", created_at=now),
        ]
        db.session.add_all(transactions)
        db.session.flush()
        db.session.add_all([
            FraudAssessment(transaction_ref="TXN-ADMIN-OLDER", risk_score=0.10, decision="allow", model_name="test", model_version="1", otp_threshold=0.5, review_threshold=0.8, feature_snapshot={}),
            FraudAssessment(transaction_ref="TXN-ADMIN-LATEST", risk_score=0.20, decision="allow", model_name="test", model_version="1", otp_threshold=0.5, review_threshold=0.8, feature_snapshot={}),
            FraudAssessment(transaction_ref="TXN-ADMIN-LATEST", risk_score=0.95, decision="review", model_name="test", model_version="1", otp_threshold=0.5, review_threshold=0.8, feature_snapshot={}),
        ])
        db.session.commit()
        self.admin_id = admin_user.user_id
        self.email = admin_user.email

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.context.pop()

    def _client(self):
        client = self.app.test_client()
        with client.session_transaction() as browser_session:
            browser_session["user_id"] = self.admin_id
            browser_session["role"] = "admin"
            browser_session["email"] = self.email
            browser_session["_authenticated_at"] = datetime.now(UTC).timestamp()
            browser_session["_last_activity_at"] = datetime.now(UTC).timestamp()
            browser_session["_csrf_token"] = "admin-transaction-csrf"
        return client

    def test_query_is_newest_first_and_supports_relevant_filters(self):
        rows = list_admin_transactions()
        self.assertEqual(
            [row.transaction_ref for row in rows],
            ["TXN-ADMIN-LATEST", "TXN-ADMIN-OLDER"],
        )
        self.assertEqual(
            rows[0].created_at_singapore.replace(tzinfo=None),
            rows[0].created_at + timedelta(hours=8),
        )
        self.assertEqual(len(list_admin_transactions(search="Alpha Shop")), 1)
        self.assertEqual(len(list_admin_transactions(search="Casey Customer")), 2)
        self.assertEqual(len(list_admin_transactions(status="flagged")), 1)
        self.assertEqual(len(list_admin_transactions(fraud_decision="allow")), 1)
        self.assertEqual(len(list_admin_transactions(fraud_decision="review")), 1)
        self.assertEqual(len(list_admin_transactions(service="UNROUTED")), 1)
        self.assertEqual(len(list_admin_transactions(min_amount="10", max_amount="30")), 1)
        today = datetime.now(UTC).strftime("%d %b %Y")
        self.assertEqual(len(list_admin_transactions(date_range=today)), 1)

    def test_admin_page_renders_real_rows_and_applies_filters(self):
        response = self._client().get("/admin?screen=transactions")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertLess(html.index("TXN-ADMIN-LATEST"), html.index("TXN-ADMIN-OLDER"))
        self.assertIn("Casey Customer", html)
        self.assertIn("Alpha Shop", html)
        self.assertIn("Not routed", html)
        self.assertIn("SGT", html)
        self.assertIn('name="transaction_min_amount"', html)
        self.assertIn('data-admin-review-form', html)
        self.assertIn('/admin/transactions/TXN-ADMIN-LATEST/review', html)

        filtered = self._client().get(
            "/admin?screen=transactions&transaction_fraud=allow&transaction_service=BANKA"
        ).get_data(as_text=True)
        self.assertIn("TXN-ADMIN-OLDER", filtered)
        self.assertNotIn("TXN-ADMIN-LATEST", filtered)

    def test_admin_can_reject_a_flagged_payment(self):
        client = self._client()
        response = client.post(
            "/admin/transactions/TXN-ADMIN-LATEST/review",
            data={
                "_csrf_token": "admin-transaction-csrf",
                "action": "reject",
            },
            follow_redirects=True,
        )

        self.assertEqual(response.status_code, 200)
        transaction = db.session.get(Transaction, "TXN-ADMIN-LATEST")
        self.assertEqual(transaction.status, "blocked")
        self.assertEqual(transaction.failure_code, "fraud_review_rejected")
        self.assertIn("Fraud review rejected", response.get_data(as_text=True))
        audit = db.session.scalar(
            db.select(AuditLog).where(
                AuditLog.entity_id == "TXN-ADMIN-LATEST",
                AuditLog.action == "payment.fraud_review_reject",
            )
        )
        self.assertIsNotNone(audit)
        self.assertEqual(audit.metadata_json["result"], "success")

    def test_review_action_requires_csrf(self):
        response = self._client().post(
            "/admin/transactions/TXN-ADMIN-LATEST/review",
            data={"action": "reject"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            db.session.get(Transaction, "TXN-ADMIN-LATEST").status,
            "flagged",
        )


if __name__ == "__main__":
    unittest.main()
