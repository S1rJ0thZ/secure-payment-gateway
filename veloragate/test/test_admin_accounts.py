"""Administrator account listing and filter regression tests."""

import os
import sys
import unittest
from datetime import UTC, date, datetime, timedelta
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["SECRET_KEY"] = "admin-account-test-secret"

from app import create_app  # noqa: E402
from control.admin_account_control import list_admin_accounts  # noqa: E402
from database import db  # noqa: E402
from entity.admin import Admin  # noqa: E402
from entity.customer import Customer  # noqa: E402
from entity.merchant import Merchant  # noqa: E402
from entity.user import User  # noqa: E402


class AdminAccountTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        now = datetime.now(UTC).replace(tzinfo=None)
        users = [
            User(email="admin@accounts.test", password_hash="unused", account_status="active", role="admin", created_at=now - timedelta(days=3)),
            User(email="customer@accounts.test", phone_num="81234567", password_hash="unused", account_status="active", role="customer", created_at=now),
            User(email="merchant@accounts.test", password_hash="unused", account_status="suspended", role="merchant", created_at=now - timedelta(days=1)),
            User(email="pending@accounts.test", password_hash="unused", account_status="inactive", role="customer", created_at=now + timedelta(days=1)),
        ]
        db.session.add_all(users)
        db.session.flush()
        admin_user, customer_user, merchant_user, pending_user = users
        db.session.add_all([
            Admin(user_id=admin_user.user_id, admin_name="Account Administrator", security_level="3"),
            Customer(user_id=customer_user.user_id, full_name="Casey Active", date_of_birth=date(1990, 1, 1)),
            Merchant(user_id=merchant_user.user_id, uen="ACCOUNT-TEST", business_name="Suspended Store", business_type="test"),
            Customer(user_id=pending_user.user_id, full_name="Pending Person", date_of_birth=date(1990, 1, 1)),
        ])
        db.session.commit()
        self.admin_id = admin_user.user_id
        self.admin_email = admin_user.email
        self.customer_id = customer_user.user_id

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.context.pop()

    def _client(self):
        client = self.app.test_client()
        with client.session_transaction() as browser_session:
            browser_session["user_id"] = self.admin_id
            browser_session["role"] = "admin"
            browser_session["email"] = self.admin_email
        return client

    def test_query_lists_only_activated_accounts_and_supports_filters(self):
        rows = list_admin_accounts()
        self.assertEqual([row.name for row in rows], ["Casey Active", "Suspended Store", "Account Administrator"])
        self.assertNotIn("Pending Person", [row.name for row in rows])
        self.assertEqual([row.name for row in list_admin_accounts(search="casey")], ["Casey Active"])
        self.assertEqual([row.name for row in list_admin_accounts(search="merchant@accounts")], ["Suspended Store"])
        self.assertEqual([row.name for row in list_admin_accounts(search=f"CUS-{self.customer_id:06d}")], ["Casey Active"])
        self.assertEqual([row.name for row in list_admin_accounts(role="merchant")], ["Suspended Store"])
        self.assertEqual([row.name for row in list_admin_accounts(status="active")], ["Casey Active", "Account Administrator"])

    def test_accounts_page_renders_rows_and_applies_filters(self):
        response = self._client().get("/admin?screen=accounts")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Casey Active", html)
        self.assertIn("Suspended Store", html)
        self.assertNotIn("Pending Person", html)
        self.assertIn(f"CUS-{self.customer_id:06d}", html)
        self.assertIn('name="account_search"', html)

        filtered = self._client().get(
            "/admin?screen=accounts&account_role=customer&account_status=active&account_search=Casey"
        ).get_data(as_text=True)
        self.assertIn("Casey Active", filtered)
        self.assertNotIn("Suspended Store", filtered)
        self.assertIn('value="Casey"', filtered)

    def test_services_page_lists_only_the_vetted_banks(self):
        html = self._client().get("/admin?screen=services").get_data(as_text=True)
        for name, code in (
            ("Simulated Bank A", "BANKA"),
            ("Simulated Bank B", "BANKB"),
            ("Simulated Bank C", "BANKC"),
        ):
            self.assertIn(name, html)
            self.assertIn(code, html)
        self.assertNotIn("Add Simulated Bank", html)
        self.assertNotIn("add-bank-modal", html)
        self.assertNotIn("Add Payment Method", html)


if __name__ == "__main__":
    unittest.main()
