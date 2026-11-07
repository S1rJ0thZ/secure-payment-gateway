"""Password-change regression tests for bcrypt-backed accounts."""

import os
import sys
import unittest
from pathlib import Path

import bcrypt


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["SECRET_KEY"] = "password-change-test-secret"

from app import create_app  # noqa: E402
from control.account_control import change_password  # noqa: E402
from database import db  # noqa: E402
from entity.user import User  # noqa: E402


class PasswordChangeTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()

        user = User(
            email="password-change@example.test",
            password_hash=bcrypt.hashpw(
                b"current-password", bcrypt.gensalt()
            ).decode("utf-8"),
            account_status="active",
            role="customer",
        )
        db.session.add(user)
        db.session.commit()
        self.user_id = user.user_id

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.context.pop()

    def test_changes_password_when_current_bcrypt_password_matches(self):
        result = change_password(
            user_id=self.user_id,
            current_password="current-password",
            new_password="Replacement-password1!",
            confirm_password="Replacement-password1!",
            ip_address="127.0.0.1",
        )

        self.assertTrue(result.success)
        stored_hash = db.session.get(User, self.user_id).password_hash.encode("utf-8")
        self.assertTrue(bcrypt.checkpw(b"Replacement-password1!", stored_hash))
        self.assertFalse(bcrypt.checkpw(b"current-password", stored_hash))

    def test_rejects_incorrect_current_password_without_changing_hash(self):
        original_hash = db.session.get(User, self.user_id).password_hash

        result = change_password(
            user_id=self.user_id,
            current_password="incorrect-password",
            new_password="Replacement-password1!",
            confirm_password="Replacement-password1!",
        )

        self.assertFalse(result.success)
        self.assertEqual(result.message, "Current password is incorrect.")
        self.assertEqual(
            db.session.get(User, self.user_id).password_hash,
            original_hash,
        )

    def test_rejects_new_passwords_missing_required_character_classes(self):
        original_hash = db.session.get(User, self.user_id).password_hash
        invalid_passwords = {
            "replacement-password1!": "uppercase letter",
            "Replacement-password!": "digit",
            "ReplacementPassword1": "special character",
            "ReplacementPassword1 ": "special character",
        }

        for password, expected_error in invalid_passwords.items():
            with self.subTest(password=password):
                result = change_password(
                    user_id=self.user_id,
                    current_password="current-password",
                    new_password=password,
                    confirm_password=password,
                )

                self.assertFalse(result.success)
                self.assertIn(expected_error, result.message)
                self.assertEqual(
                    db.session.get(User, self.user_id).password_hash,
                    original_hash,
                )


if __name__ == "__main__":
    unittest.main()
