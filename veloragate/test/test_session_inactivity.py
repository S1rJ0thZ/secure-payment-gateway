"""Authenticated browser-session lifetime and inactivity regression tests."""

import os
import sys
import time
import unittest
from datetime import date
from pathlib import Path

import bcrypt


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["SECRET_KEY"] = "session-inactivity-test-secret"

from app import create_app  # noqa: E402
from database import db  # noqa: E402
from entity.customer import Customer  # noqa: E402
from entity.user import User  # noqa: E402


class SessionInactivityTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()

        user = User(
            email="session-policy@example.test",
            password_hash=bcrypt.hashpw(
                b"Current-password1!", bcrypt.gensalt()
            ).decode("utf-8"),
            account_status="active",
            role="customer",
        )
        db.session.add(user)
        db.session.flush()
        db.session.add(
            Customer(
                user_id=user.user_id,
                full_name="Session Policy Customer",
                date_of_birth=date(1990, 1, 1),
            )
        )
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.context.pop()

    def _login(self, *, remember: bool):
        client = self.app.test_client()
        with client.session_transaction() as browser_session:
            browser_session["_csrf_token"] = "session-policy-csrf"

        data = {
            "_csrf_token": "session-policy-csrf",
            "email": "session-policy@example.test",
            "password": "Current-password1!",
        }
        if remember:
            data["remember"] = "on"
        response = client.post("/login", data=data)
        self.assertEqual(response.status_code, 302)
        return client, response

    def test_remember_me_only_controls_cookie_persistence(self):
        self.assertEqual(self.app.config["SESSION_IDLE_TIMEOUT_SECONDS"], 1800)

        session_client, session_response = self._login(remember=False)
        session_cookie = next(
            value
            for value in session_response.headers.getlist("Set-Cookie")
            if value.startswith("veloragate_session=")
        )
        self.assertNotIn("Expires=", session_cookie)
        with session_client.session_transaction() as browser_session:
            self.assertFalse(browser_session.permanent)

        remembered_client, remembered_response = self._login(remember=True)
        remembered_cookie = next(
            value
            for value in remembered_response.headers.getlist("Set-Cookie")
            if value.startswith("veloragate_session=")
        )
        self.assertIn("Expires=", remembered_cookie)
        with remembered_client.session_transaction() as browser_session:
            self.assertTrue(browser_session.permanent)

    def test_idle_timeout_applies_with_and_without_remember_me(self):
        for remember in (False, True):
            with self.subTest(remember=remember):
                client, _ = self._login(remember=remember)
                with client.session_transaction() as browser_session:
                    browser_session["_last_activity_at"] = (
                        time.time()
                        - self.app.config["SESSION_IDLE_TIMEOUT_SECONDS"]
                        - 1
                    )

                response = client.get("/customer")

                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.headers["Location"].endswith("/login"))
                with client.session_transaction() as browser_session:
                    self.assertNotIn("user_id", browser_session)

    def test_protected_request_refreshes_recent_activity(self):
        client, _ = self._login(remember=False)
        previous_activity = time.time() - 60
        with client.session_transaction() as browser_session:
            browser_session["_last_activity_at"] = previous_activity

        response = client.get("/customer")

        self.assertEqual(response.status_code, 200)
        with client.session_transaction() as browser_session:
            self.assertGreater(
                browser_session["_last_activity_at"], previous_activity
            )

    def test_logout_prevents_protected_page_from_being_restored(self):
        client, _ = self._login(remember=False)

        portal_response = client.get("/customer")

        self.assertEqual(portal_response.status_code, 200)
        self.assertEqual(
            portal_response.headers["Cache-Control"],
            "no-store, no-cache, private, max-age=0",
        )
        self.assertEqual(portal_response.headers["Pragma"], "no-cache")
        self.assertEqual(portal_response.headers["Expires"], "0")

        with client.session_transaction() as browser_session:
            csrf_token = browser_session["_csrf_token"]
        logout_response = client.post(
            "/logout", data={"_csrf_token": csrf_token}
        )

        self.assertEqual(logout_response.status_code, 302)
        back_navigation_response = client.get("/customer")
        self.assertEqual(back_navigation_response.status_code, 302)
        self.assertTrue(
            back_navigation_response.headers["Location"].endswith("/login")
        )

    def test_thirty_day_absolute_limit_is_separate_from_idle_timeout(self):
        client, _ = self._login(remember=True)
        with client.session_transaction() as browser_session:
            browser_session["_authenticated_at"] = (
                time.time()
                - self.app.permanent_session_lifetime.total_seconds()
                - 1
            )
            browser_session["_last_activity_at"] = time.time()

        response = client.get("/customer")

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/login"))

    def test_legacy_session_without_activity_metadata_requires_login(self):
        client = self.app.test_client()
        with client.session_transaction() as browser_session:
            browser_session["user_id"] = 1
            browser_session["role"] = "customer"
            browser_session["email"] = "session-policy@example.test"

        response = client.get("/customer")

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/login"))


if __name__ == "__main__":
    unittest.main()
