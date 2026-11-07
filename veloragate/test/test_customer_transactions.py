"""Customer transaction-history ownership, ordering and rendering tests."""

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
os.environ["SECRET_KEY"] = "customer-transaction-test-secret"

from app import create_app  # noqa: E402
from control.customer_dashboard_control import load_customer_dashboard  # noqa: E402
from control.customer_transaction_control import list_customer_transactions  # noqa: E402
from database import db  # noqa: E402
from entity.customer import Customer  # noqa: E402
from entity.merchant import Merchant  # noqa: E402
from entity.payment_method import PaymentMethod  # noqa: E402
from entity.transaction import Transaction  # noqa: E402
from entity.user import User  # noqa: E402


class CustomerTransactionTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        merchant_user = User(
            email="merchant@customer-history.test", password_hash="unused",
            account_status="active", role="merchant",
        )
        customer_user = User(
            email="customer@history.test", password_hash="unused",
            account_status="active", role="customer",
        )
        other_customer_user = User(
            email="other-customer@history.test", password_hash="unused",
            account_status="active", role="customer",
        )
        db.session.add_all([merchant_user, customer_user, other_customer_user])
        db.session.flush()
        db.session.add_all([
            Merchant(user_id=merchant_user.user_id, uen="CUSTOMER-HISTORY-UEN",
                     business_name="History Merchant", business_type="test"),
            Customer(user_id=customer_user.user_id, full_name="History Customer", date_of_birth=date(1990, 4, 12)),
            Customer(user_id=other_customer_user.user_id, full_name="Other Customer", date_of_birth=date(1988, 9, 23)),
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
                transaction_ref="TXN-CUSTOMER-OLDER", merchant_id=merchant_user.user_id,
                customer_id=customer_user.user_id, payment_method_id=method.method_id,
                order_reference="ORDER-CUSTOMER-OLD", amount=Decimal("12.00"), currency="SGD",
                transaction_type="payment", status="approved", idempotency_key="customer-history-old-1",
                checkout_expires_at=now + timedelta(minutes=15), settlement_status="not_started",
                created_at=now - timedelta(hours=1),
            ),
            Transaction(
                transaction_ref="TXN-CUSTOMER-LATEST", merchant_id=merchant_user.user_id,
                customer_id=customer_user.user_id, payment_method_id=method.method_id,
                order_reference="ORDER-CUSTOMER-LATEST", amount=Decimal("33.40"), currency="SGD",
                transaction_type="payment", status="declined", idempotency_key="customer-history-new-1",
                checkout_expires_at=now + timedelta(minutes=15), failure_code="insufficient_funds",
                settlement_status="not_started", created_at=now,
            ),
            Transaction(
                transaction_ref="TXN-OTHER-CUSTOMER", merchant_id=merchant_user.user_id,
                customer_id=other_customer_user.user_id, payment_method_id=method.method_id,
                order_reference="ORDER-OTHER-CUSTOMER", amount=Decimal("88.00"), currency="SGD",
                transaction_type="payment", status="approved", idempotency_key="other-customer-history-1",
                checkout_expires_at=now + timedelta(minutes=15), settlement_status="settled",
                created_at=now + timedelta(minutes=1),
            ),
        ])
        db.session.commit()
        self.customer_id = customer_user.user_id
        self.email = customer_user.email

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.context.pop()

    def _client(self):
        client = self.app.test_client()
        with client.session_transaction() as browser_session:
            browser_session["user_id"] = self.customer_id
            browser_session["role"] = "customer"
            browser_session["email"] = self.email
            browser_session["_authenticated_at"] = datetime.now(UTC).timestamp()
            browser_session["_last_activity_at"] = datetime.now(UTC).timestamp()
        return client

    def test_query_is_newest_first_and_isolated_to_customer(self):
        rows = list_customer_transactions(self.customer_id)
        self.assertEqual(
            [row.transaction_ref for row in rows],
            ["TXN-CUSTOMER-LATEST", "TXN-CUSTOMER-OLDER"],
        )
        self.assertNotIn("TXN-OTHER-CUSTOMER", [row.transaction_ref for row in rows])

    def test_dashboard_summary_is_scoped_and_database_backed(self):
        dashboard = load_customer_dashboard(self.customer_id)
        self.assertEqual(dashboard.total_payments, 2)
        self.assertEqual(dashboard.successful, 1)
        self.assertEqual(dashboard.pending, 0)
        self.assertEqual(dashboard.flagged, 0)
        self.assertEqual(dashboard.successful_value, Decimal("12.00"))
        self.assertEqual(sum(dashboard.daily_values), 2)

    def test_history_and_recent_tables_render_real_customer_rows(self):
        response = self._client().get("/customer?screen=history")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn('data-initial-screen="history"', html)
        self.assertLess(html.index("TXN-CUSTOMER-LATEST"), html.index("TXN-CUSTOMER-OLDER"))
        self.assertIn("History Merchant", html)
        self.assertIn("insufficient_funds", html)
        self.assertNotIn("TXN-OTHER-CUSTOMER", html)
        self.assertIn('data-chart-source="customer_activity"', html)
        self.assertIn('"customer_activity"', html)
        self.assertIn('SGD 12.00 successfully paid', html)

        filtered = self._client().get(
            "/customer?screen=history&customer_transaction_status=approved"
        ).get_data(as_text=True)
        self.assertIn("TXN-CUSTOMER-OLDER", filtered)
        # The unfiltered recent table still contains the latest row, while the
        # history table applies the selected filter.
        self.assertEqual(filtered.count("TXN-CUSTOMER-LATEST"), 2)


if __name__ == "__main__":
    unittest.main()
