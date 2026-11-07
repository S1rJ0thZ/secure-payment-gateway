"""Merchant transaction-list ownership, ordering and rendering tests."""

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
os.environ["SECRET_KEY"] = "merchant-transaction-test-secret"

from app import create_app  # noqa: E402
from control.merchant_dashboard_control import load_merchant_dashboard  # noqa: E402
from control.merchant_transaction_control import list_merchant_transactions  # noqa: E402
from database import db  # noqa: E402
from entity.customer import Customer  # noqa: E402
from entity.merchant import Merchant  # noqa: E402
from entity.payment_method import PaymentMethod  # noqa: E402
from entity.transaction import Transaction  # noqa: E402
from entity.user import User  # noqa: E402


class MerchantTransactionTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        merchant_user = User(
            email="merchant@transactions.test", password_hash="unused",
            account_status="active", role="merchant",
        )
        other_merchant_user = User(
            email="other-merchant@transactions.test", password_hash="unused",
            account_status="active", role="merchant",
        )
        customer_user = User(
            email="customer@transactions.test", password_hash="unused",
            account_status="active", role="customer",
        )
        db.session.add_all([merchant_user, other_merchant_user, customer_user])
        db.session.flush()
        db.session.add_all([
            Merchant(user_id=merchant_user.user_id, uen="TXN-UEN-1",
                     business_name="Transaction Merchant", business_type="test"),
            Merchant(user_id=other_merchant_user.user_id, uen="TXN-UEN-2",
                     business_name="Other Merchant", business_type="test"),
            Customer(user_id=customer_user.user_id, full_name="Test Customer", date_of_birth=date(1992, 6, 15)),
        ])
        method = PaymentMethod(
            method_code="card", method_type="credit_card",
            provider_name="Simulated Card Network", api_endpoint="test",
            adapter_key="card", is_active=True,
        )
        db.session.add(method)
        db.session.flush()
        now = datetime.now(UTC).replace(tzinfo=None)
        db.session.add_all([
            Transaction(
                transaction_ref="TXN-OLDER-MERCHANT", merchant_id=merchant_user.user_id,
                customer_id=customer_user.user_id, payment_method_id=method.method_id,
                order_reference="ORDER-OLD", amount=Decimal("10.00"), currency="SGD",
                transaction_type="payment", status="approved", idempotency_key="idem-old-merchant-0001",
                checkout_expires_at=now + timedelta(minutes=15), bank_authorisation_ref="BANKA:10",
                settlement_status="not_started", created_at=now - timedelta(hours=1),
            ),
            Transaction(
                transaction_ref="TXN-LATEST-MERCHANT", merchant_id=merchant_user.user_id,
                order_reference="ORDER-LATEST", amount=Decimal("25.50"), currency="SGD",
                transaction_type="payment", status="pending", idempotency_key="idem-new-merchant-0001",
                checkout_expires_at=now + timedelta(minutes=15), settlement_status="not_started",
                created_at=now,
            ),
            Transaction(
                transaction_ref="TXN-OTHER-MERCHANT", merchant_id=other_merchant_user.user_id,
                order_reference="ORDER-PRIVATE", amount=Decimal("99.00"), currency="SGD",
                transaction_type="payment", status="approved", idempotency_key="idem-other-merchant-01",
                checkout_expires_at=now + timedelta(minutes=15), settlement_status="settled",
                created_at=now + timedelta(minutes=1),
            ),
        ])
        db.session.commit()
        self.merchant_id = merchant_user.user_id
        self.email = merchant_user.email

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.context.pop()

    def _client(self):
        client = self.app.test_client()
        with client.session_transaction() as browser_session:
            browser_session["user_id"] = self.merchant_id
            browser_session["role"] = "merchant"
            browser_session["email"] = self.email
            browser_session["_authenticated_at"] = datetime.now(UTC).timestamp()
            browser_session["_last_activity_at"] = datetime.now(UTC).timestamp()
        return client

    def test_query_is_newest_first_and_isolated_to_merchant(self):
        rows = list_merchant_transactions(self.merchant_id)
        self.assertEqual(
            [row.transaction_ref for row in rows],
            ["TXN-LATEST-MERCHANT", "TXN-OLDER-MERCHANT"],
        )
        self.assertNotIn("TXN-OTHER-MERCHANT", [row.transaction_ref for row in rows])
        self.assertEqual(
            rows[0].created_at_singapore.replace(tzinfo=None),
            rows[0].created_at + timedelta(hours=8),
        )

    def test_dashboard_and_statistics_are_database_backed(self):
        reference_now = datetime.now(UTC)
        db.session.add(
            Transaction(
                transaction_ref="TXN-OUTSIDE-DEFAULT-RANGE",
                merchant_id=self.merchant_id,
                order_reference="ORDER-TEN-DAYS-OLD",
                amount=Decimal("100.00"),
                currency="SGD",
                transaction_type="payment",
                status="approved",
                idempotency_key="idem-outside-default-range-0001",
                checkout_expires_at=reference_now.replace(tzinfo=None),
                settlement_status="settled",
                created_at=(reference_now - timedelta(days=10)).replace(tzinfo=None),
            )
        )
        db.session.commit()

        dashboard = load_merchant_dashboard(
            self.merchant_id,
            now=reference_now,
        )
        self.assertEqual(dashboard.total_transactions, 2)
        self.assertEqual(dashboard.payment_value, Decimal("10.00"))
        self.assertEqual(dashboard.successful, 1)
        self.assertEqual(dashboard.in_progress, 1)
        self.assertEqual(dashboard.success_rate, 50.0)
        self.assertEqual(sum(dashboard.daily_counts), 2)
        self.assertEqual(sum(dashboard.daily_values), 10.0)

        empty_range = load_merchant_dashboard(
            self.merchant_id,
            date_range="01 Jan 2000 to 02 Jan 2000",
        )
        self.assertEqual(empty_range.total_transactions, 0)
        self.assertEqual(empty_range.payment_value, Decimal("0"))
        self.assertEqual(empty_range.range_label, "Selected range")

    def test_transactions_page_renders_real_rows_and_filters(self):
        response = self._client().get("/merchant?screen=transactions")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertLess(html.index("TXN-LATEST-MERCHANT"), html.index("TXN-OLDER-MERCHANT"))
        self.assertIn("Test Customer", html)
        self.assertIn("Awaiting customer", html)
        self.assertIn("BANKA:10", html)
        self.assertIn("SGT", html)
        self.assertNotIn("TXN-OTHER-MERCHANT", html)
        self.assertIn('data-chart-source="merchant_dashboard_value"', html)
        self.assertIn('data-chart-source="merchant_statistics_volume"', html)
        self.assertIn('SGD 10.00', html)
        self.assertIn('name="statistics_date_range"', html)

        filtered = self._client().get(
            "/merchant?screen=transactions&transaction_status=approved"
        ).get_data(as_text=True)
        self.assertIn("TXN-OLDER-MERCHANT", filtered)
        # The dashboard's recent table remains unfiltered while the dedicated
        # transaction table applies the selected status.
        self.assertEqual(filtered.count("TXN-LATEST-MERCHANT"), 2)


if __name__ == "__main__":
    unittest.main()
