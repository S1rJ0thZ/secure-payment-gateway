"""Merchant settlement account and credential-readiness tests."""

import os
import sys
import time
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from cryptography.fernet import Fernet


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["SECRET_KEY"] = "merchant-bank-account-test-secret"
os.environ["BANK_ACCOUNT_VAULT_KEY"] = Fernet.generate_key().decode()
os.environ["BANK_ACCOUNT_FINGERPRINT_KEY"] = "merchant-bank-fingerprint-test-key"
os.environ["CARD_NETWORK_API_URL"] = "http://network.invalid/api/network"
os.environ["CARD_NETWORK_API_KEY"] = "test-network-api-key"
os.environ["CARD_NETWORK_SIGNING_KEY"] = "test-network-signing-key"

from app import create_app  # noqa: E402
from boundary.payment_boundary import _merchant_from_credentials  # noqa: E402
from control.merchant_api_control import (  # noqa: E402
    issue_credential,
    revoke_credential,
    rotate_credential,
)
from control.merchant_bank_account_control import add_bank_account  # noqa: E402
from database import db  # noqa: E402
from entity.merchant import Merchant  # noqa: E402
from entity.merchant_api_key import MerchantAPIKey  # noqa: E402
from entity.merchant_bank_account import MerchantBankAccount  # noqa: E402
from entity.user import User  # noqa: E402
from utc_clock import utc_now  # noqa: E402


class MerchantBankAccountTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        user = User(
            email="merchant@settlement.test",
            password_hash="unused",
            account_status="active",
            role="merchant",
        )
        db.session.add(user)
        db.session.flush()
        db.session.add(
            Merchant(
                user_id=user.user_id,
                uen="TEST-SETTLEMENT-UEN",
                business_name="Settlement Test Merchant",
                business_type="test",
            )
        )
        db.session.commit()
        self.merchant_id = user.user_id

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.context.pop()

    def test_verified_account_is_required_and_stored_encrypted(self):
        blocked = issue_credential(self.merchant_id)
        self.assertFalse(blocked.success)
        self.assertIn("settlement bank account", blocked.message)

        with patch(
            "control.merchant_bank_account_control._verify_with_network",
            return_value=(True, "SGD"),
        ):
            saved = add_bank_account(
                self.merchant_id,
                bank_code="BANKA",
                account_number="A100000001",
                account_holder_name="Alice Tan",
            )
        self.assertTrue(saved.success, saved.message)
        record = db.session.scalar(db.select(MerchantBankAccount))
        self.assertEqual(record.last_four, "0001")
        self.assertEqual(record.status, "verified")
        self.assertTrue(record.is_default)
        self.assertNotIn("A100000001", record.encrypted_account_number)
        self.assertEqual(len(record.account_number_fingerprint), 64)

        issued = issue_credential(self.merchant_id)
        self.assertTrue(issued.success, issued.message)
        self.assertTrue(issued.credential.client_secret.startswith("vg_test_secret_"))

    def test_rotation_overlap_expiry_and_manual_revocation(self):
        """Verify overlap, expiry, ownership, and manual revocation."""
        def authenticates(credential):
            """Check whether a request using the issued credential authenticates."""
            with self.app.test_request_context(
                headers={
                    "X-Client-ID": credential.client_id,
                    "X-Client-Secret": credential.client_secret,
                }
            ):
                return _merchant_from_credentials() is not None

        with patch(
            "control.merchant_bank_account_control._verify_with_network",
            return_value=(True, "SGD"),
        ):
            saved = add_bank_account(
                self.merchant_id,
                bank_code="BANKA",
                account_number="A100000001",
                account_holder_name="Alice Tan",
            )
        self.assertTrue(saved.success, saved.message)

        original = issue_credential(self.merchant_id).credential
        before_rotation = utc_now()
        rotation = rotate_credential(self.merchant_id)
        self.assertTrue(rotation.success, rotation.message)
        replacement = rotation.credential
        original_row = db.session.get(MerchantAPIKey, original.key_id)
        self.assertGreaterEqual(original_row.expiry_time, before_rotation + timedelta(hours=24))
        self.assertLessEqual(original_row.expiry_time, utc_now() + timedelta(hours=24))
        self.assertFalse(revoke_credential(self.merchant_id + 1, original.key_id).success)
        self.assertTrue(authenticates(original))
        self.assertTrue(authenticates(replacement))
        self.assertFalse(rotate_credential(self.merchant_id).success)
        self.assertFalse(issue_credential(self.merchant_id).success)

        original_row.expiry_time = utc_now() - timedelta(seconds=1)
        earlier_expiry = utc_now() + timedelta(hours=1)
        replacement_row = db.session.get(MerchantAPIKey, replacement.key_id)
        replacement_row.expiry_time = earlier_expiry
        db.session.commit()
        self.assertEqual(original_row.effective_status, "expired")
        self.assertFalse(authenticates(original))

        next_rotation = rotate_credential(self.merchant_id)
        self.assertTrue(next_rotation.success, next_rotation.message)
        self.assertEqual(replacement_row.expiry_time, earlier_expiry)
        self.assertTrue(authenticates(replacement))
        self.assertTrue(revoke_credential(self.merchant_id, replacement.key_id).success)
        self.assertEqual(replacement_row.effective_status, "revoked")
        self.assertFalse(authenticates(replacement))
        self.assertTrue(authenticates(next_rotation.credential))

    def test_failed_bank_match_is_not_saved(self):
        with patch(
            "control.merchant_bank_account_control._verify_with_network",
            return_value=(False, None),
        ):
            result = add_bank_account(
                self.merchant_id,
                bank_code="BANKB",
                account_number="B100000001",
                account_holder_name="Wrong Name",
            )
        self.assertFalse(result.success)
        self.assertEqual(db.session.query(MerchantBankAccount).count(), 0)

    def test_portal_exposes_settlement_form_and_credential_gate(self):
        client = self.app.test_client()
        with client.session_transaction() as browser_session:
            browser_session["user_id"] = self.merchant_id
            browser_session["role"] = "merchant"
            browser_session["email"] = "merchant@settlement.test"
            browser_session["_authenticated_at"] = time.time()
            browser_session["_last_activity_at"] = time.time()
        response = client.get("/merchant?screen=settlement")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Verify and Save Account", html)
        self.assertIn("Add Settlement Account", html)
        self.assertNotIn('value="A100000001"', html)
        self.assertNotIn("Payment Requests", html)
        self.assertNotIn("Create Payment Request", html)

        with client.session_transaction() as browser_session:
            csrf_token = browser_session["_csrf_token"]
        with patch(
            "control.merchant_bank_account_control._verify_with_network",
            return_value=(True, "SGD"),
        ):
            saved = client.post(
                "/merchant/settlement-account",
                data={
                    "_csrf_token": csrf_token,
                    "bank_code": "BANKA",
                    "account_number": "A100000001",
                    "account_holder_name": "Alice Tan",
                },
            )
        self.assertEqual(saved.status_code, 302)
        self.assertIn("screen=settlement", saved.headers["Location"])
        self.assertEqual(db.session.query(MerchantBankAccount).count(), 1)


if __name__ == "__main__":
    unittest.main()
