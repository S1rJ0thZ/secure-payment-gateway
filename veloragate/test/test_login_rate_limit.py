"""Regression tests for repeated failed-login throttling."""

import os
import sys
import unittest
from pathlib import Path

import bcrypt


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["SECRET_KEY"] = "login-rate-limit-test-secret"

from app import create_app  # noqa: E402
from control.login_rate_limit_control import LoginRateLimiter  # noqa: E402
from database import db  # noqa: E402
from entity.user import User  # noqa: E402


class LoginRateLimiterTests(unittest.TestCase):
    def test_limit_expires_and_success_can_clear_failures(self):
        now = [100.0]
        limiter = LoginRateLimiter(
            max_attempts=2,
            window_seconds=60,
            clock=lambda: now[0],
        )
        keys = ("ip:127.0.0.1",)

        limiter.record_failure(keys)
        self.assertIsNone(limiter.retry_after(keys))
        limiter.record_failure(keys)
        self.assertEqual(limiter.retry_after(keys), 60)

        limiter.clear(keys)
        self.assertIsNone(limiter.retry_after(keys))

        limiter.record_failure(keys)
        limiter.record_failure(keys)
        now[0] += 60
        self.assertIsNone(limiter.retry_after(keys))


class LoginBoundaryRateLimitTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.app.config.update(TESTING=True)
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        db.session.add(User(
            email="limited@example.test",
            password_hash=bcrypt.hashpw(
                b"correct-password", bcrypt.gensalt()
            ).decode("utf-8"),
            account_status="active",
            role="customer",
        ))
        db.session.commit()
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.context.pop()

    def _post_login(self, password: str):
        with self.client.session_transaction() as session:
            session["_csrf_token"] = "test-csrf-token"
        return self.client.post(
            "/login",
            data={
                "email": "limited@example.test",
                "password": password,
                "_csrf_token": "test-csrf-token",
            },
        )

    def test_sixth_request_is_limited_after_five_failures(self):
        for _ in range(5):
            self.assertEqual(self._post_login("wrong-password").status_code, 302)

        response = self._post_login("correct-password")

        self.assertEqual(response.status_code, 429)
        self.assertGreaterEqual(int(response.headers["Retry-After"]), 1)
        self.assertIn(b"Too many failed login attempts", response.data)

    def test_successful_login_clears_previous_failures(self):
        for _ in range(4):
            self.assertEqual(self._post_login("wrong-password").status_code, 302)

        self.assertEqual(self._post_login("correct-password").status_code, 302)

        for _ in range(5):
            self.assertEqual(self._post_login("wrong-password").status_code, 302)
        self.assertEqual(self._post_login("wrong-password").status_code, 429)


if __name__ == "__main__":
    unittest.main()
