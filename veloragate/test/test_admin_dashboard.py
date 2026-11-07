"""Administrator dashboard summary and rendering regression tests."""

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
os.environ["SECRET_KEY"] = "admin-dashboard-test-secret"

from app import create_app  # noqa: E402
from control.admin_dashboard_control import load_admin_dashboard  # noqa: E402
from control.admin_report_control import load_admin_report  # noqa: E402
from control.audit_log_control import record_audit_log  # noqa: E402
from database import db  # noqa: E402
from entity.admin import Admin  # noqa: E402
from entity.customer import Customer  # noqa: E402
from entity.fraud_assessment import FraudAssessment  # noqa: E402
from entity.merchant import Merchant  # noqa: E402
from entity.transaction import Transaction  # noqa: E402
from entity.user import User  # noqa: E402


class AdminDashboardTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        now = datetime.now(UTC).replace(tzinfo=None)
        users = [
            User(email="admin@dashboard.test", password_hash="unused", account_status="active", role="admin", created_at=now),
            User(email="customer@dashboard.test", password_hash="unused", account_status="active", role="customer", created_at=now),
            User(email="merchant@dashboard.test", password_hash="unused", account_status="active", role="merchant", created_at=now),
            User(email="inactive@dashboard.test", password_hash="unused", account_status="inactive", role="customer", created_at=now),
        ]
        db.session.add_all(users)
        db.session.flush()
        admin_user, customer_user, merchant_user, inactive_user = users
        db.session.add_all(
            [
                Admin(user_id=admin_user.user_id, admin_name="Dashboard Admin", security_level="3"),
                Customer(user_id=customer_user.user_id, full_name="Dashboard Customer", date_of_birth=date(1990, 1, 1)),
                Customer(user_id=inactive_user.user_id, full_name="Inactive Customer", date_of_birth=date(1990, 1, 1)),
                Merchant(user_id=merchant_user.user_id, uen="DASHBOARD-1", business_name="Dashboard Store", business_type="test"),
            ]
        )
        transactions = [
            Transaction(transaction_ref="DASH-APPROVED", merchant_id=merchant_user.user_id, customer_id=customer_user.user_id, order_reference="ORDER-1", amount=Decimal("25.50"), currency="SGD", transaction_type="payment", status="approved", idempotency_key="dashboard-1", checkout_expires_at=now + timedelta(minutes=15), settlement_status="not_started", created_at=now),
            Transaction(transaction_ref="DASH-FLAGGED", merchant_id=merchant_user.user_id, customer_id=customer_user.user_id, order_reference="ORDER-2", amount=Decimal("80.00"), currency="SGD", transaction_type="payment", status="blocked", idempotency_key="dashboard-2", checkout_expires_at=now + timedelta(minutes=15), settlement_status="not_started", created_at=now),
        ]
        db.session.add_all(transactions)
        db.session.flush()
        db.session.add(FraudAssessment(transaction_ref="DASH-FLAGGED", risk_score=0.99, decision="review", model_name="test", model_version="1", otp_threshold=0.5, review_threshold=0.8, feature_snapshot={}))
        db.session.commit()
        record_audit_log(action="admin.login", entity_type="session", actor_id=admin_user.user_id, metadata={"result": "success"})
        self.admin_id = admin_user.user_id
        self.admin_email = admin_user.email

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
            browser_session["_authenticated_at"] = datetime.now(UTC).timestamp()
            browser_session["_last_activity_at"] = datetime.now(UTC).timestamp()
        return client

    def test_summary_uses_current_database_values(self):
        dashboard = load_admin_dashboard()
        self.assertEqual(dashboard.customer_count, 1)
        self.assertEqual(dashboard.merchant_count, 1)
        self.assertEqual(dashboard.transactions_today, 2)
        self.assertEqual(dashboard.payment_value_today, Decimal("25.50"))
        self.assertEqual(dashboard.flagged_today, 1)
        self.assertEqual(dashboard.configured_banks, 3)
        self.assertEqual(sum(dashboard.hourly_values), 2)
        self.assertEqual(dashboard.outcome_values, (1, 0, 1, 0))
        self.assertEqual(dashboard.recent_events[0].title, "Admin Login")
        self.assertEqual(dashboard.fraud_model_name, "XGBoost")
        self.assertEqual(dashboard.fraud_model_version, "fraud-v1")
        self.assertEqual(dashboard.fraud_model_trained_rows, 1_296_675)
        self.assertAlmostEqual(dashboard.fraud_model_precision, 0.3796)
        self.assertAlmostEqual(dashboard.fraud_model_recall, 0.9469)
        self.assertAlmostEqual(dashboard.fraud_model_f1, 0.542)

    def test_dashboard_renders_real_metrics_and_chart_payload(self):
        response = self._client().get("/admin")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn('data-count="25.50"', html)
        self.assertIn('data-count="2"', html)
        self.assertIn('data-chart-source="hourly"', html)
        self.assertIn('"values": [1, 0, 1, 0]', html)
        self.assertIn("Admin Login", html)
        self.assertNotIn("illustrative for the static design preview", html)
        self.assertIn("XGBoost · fraud-v1 · 1,296,675 training rows", html)
        self.assertIn("Held-out test metrics", html)
        self.assertIn("38.0%", html)
        self.assertIn("94.7%", html)
        self.assertIn("54.2%", html)
        self.assertNotIn("Model version v1.0-demo", html)
        self.assertNotIn("Demo metrics", html)

    def test_report_uses_filtered_database_values(self):
        approved = db.session.get(Transaction, "DASH-APPROVED")
        now = datetime.now(UTC).replace(tzinfo=None)
        db.session.add(
            Transaction(
                transaction_ref="DASH-OUTSIDE-REPORT-WINDOW",
                merchant_id=approved.merchant_id,
                order_reference="ORDER-OUTSIDE-30-DAYS",
                amount=Decimal("500.00"),
                currency="SGD",
                transaction_type="payment",
                status="approved",
                idempotency_key="dashboard-outside-report-window",
                checkout_expires_at=now,
                settlement_status="settled",
                created_at=now - timedelta(days=31),
            )
        )
        db.session.commit()

        report = load_admin_report(report_type="transactional")
        self.assertEqual(report.total_volume, 2)
        self.assertEqual(report.total_value, Decimal("25.50"))
        self.assertEqual(report.successful, 1)
        self.assertEqual(report.failed, 1)
        self.assertEqual(report.flagged, 0)
        self.assertEqual(report.success_rate, 50.0)
        self.assertEqual(report.failure_rate, 50.0)
        self.assertEqual(report.range_label, "Last 30 days")
        self.assertEqual(len(report.daily_labels), 30)
        self.assertEqual(sum(report.daily_values), 25.5)
        self.assertEqual(
            [metric.label for metric in report.metrics],
            [
                "Approved Value",
                "Transaction Volume",
                "Approved Payments",
                "Average Approved Value",
            ],
        )

        successful = load_admin_report(status_filter="successful")
        self.assertEqual(successful.total_volume, 1)
        self.assertEqual(successful.outcome_values, (1, 0, 0, 0))

        success_report = load_admin_report(report_type="success")
        self.assertEqual(success_report.primary_chart_title, "Payment Success Rate by Day")
        self.assertEqual(success_report.secondary_chart_title, "Success vs Failure")
        self.assertEqual(
            [metric.label for metric in success_report.metrics],
            ["Successful Payments", "Failed Payments", "Success Rate", "Failure Rate"],
        )

        fraud_report = load_admin_report(report_type="fraud")
        self.assertEqual(fraud_report.primary_chart_title, "Fraud-Affected Payments by Day")
        self.assertEqual(fraud_report.secondary_chart_title, "Fraud Disposition")
        self.assertEqual(fraud_report.secondary_chart_values, (0, 1, 1))
        self.assertEqual(
            [metric.display for metric in fraud_report.metrics],
            ["0", "1", "50.0%", "SGD 80.00"],
        )

    def test_generate_report_renders_metrics_and_charts(self):
        response = self._client().get(
            "/admin?screen=reports&generate_report=1&report_type=transactional"
        )
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Transactional &amp; Financial Report", html)
        self.assertIn("Dashboard Store", html)
        self.assertIn('data-count="25.50"', html)
        self.assertIn("Average Approved Value", html)
        self.assertIn("Defaults to last 30 days", html)
        self.assertNotIn("Operational Report", html)
        self.assertNotIn('option value="financial"', html)
        self.assertNotIn('option value="volume"', html)
        self.assertIn('data-chart-source="admin_report_primary"', html)
        self.assertIn('data-chart-source="admin_report_secondary"', html)
        self.assertIn('data-chart="bar"', html)
        self.assertIn('"admin_report_primary"', html)
        self.assertNotIn("Report generation requires backend transaction data", html)

        success_html = self._client().get(
            "/admin?screen=reports&generate_report=1&report_type=success"
        ).get_data(as_text=True)
        self.assertIn("Successful Payments", success_html)
        self.assertIn("Failed Payments", success_html)
        self.assertIn("Success vs Failure", success_html)
        self.assertNotIn("Average Approved Value", success_html)

        fraud_html = self._client().get(
            "/admin?screen=reports&generate_report=1&report_type=fraud"
        ).get_data(as_text=True)
        self.assertIn("Flagged for Review", fraud_html)
        self.assertIn("Blocked Payments", fraud_html)
        self.assertIn("Fraud-Affected Rate", fraud_html)
        self.assertIn("At-Risk Value", fraud_html)
        self.assertIn("Fraud Disposition", fraud_html)

    def test_admin_can_save_live_supplementary_fraud_rules(self):
        client = self._client()
        page = client.get("/admin?screen=fraud")
        self.assertEqual(page.status_code, 200)
        with client.session_transaction() as browser_session:
            csrf = browser_session["_csrf_token"]
        configuration = {
            "high-amount": {"enabled": True, "threshold": 5000, "action": "otp"},
            "rapid-repeat": {"enabled": False, "threshold": 60, "action": "otp"},
            "high-risk-score": {
                "enabled": False,
                "threshold": 56,
                "action": "review",
            },
            "unusual-time": {
                "enabled": False,
                "startTime": "22:00",
                "endTime": "06:00",
                "action": "otp",
            },
        }
        response = client.post(
            "/admin/fraud-rules",
            json=configuration,
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["active_count"], 1)

        rendered = client.get("/admin?screen=fraud").get_data(as_text=True)
        self.assertIn("Live enforcement", rendered)
        self.assertIn("1 of 4 enabled", rendered)
        self.assertIn('data-save-url="/admin/fraud-rules"', rendered)
        self.assertNotIn("Not enforced in the payment flow", rendered)


if __name__ == "__main__":
    unittest.main()
