"""Registration password-policy regression tests."""

import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from control.registration_control import (  # noqa: E402
    register_customer,
    register_merchant,
)


class RegistrationPasswordPolicyTests(unittest.TestCase):
    INVALID_PASSWORDS = {
        "password1!": "uppercase letter",
        "Password!": "digit",
        "Password1": "special character",
        "Password1 ": "special character",
    }

    def test_customer_registration_rejects_missing_character_classes(self):
        for password, expected_error in self.INVALID_PASSWORDS.items():
            with self.subTest(password=password):
                result = register_customer(
                    full_name="Policy Test Customer",
                    birth_date="1990-01-01",
                    email="customer@password-policy.test",
                    phone_num="",
                    password=password,
                    confirm_password=password,
                    accepted_terms=True,
                )

                self.assertFalse(result.success)
                self.assertIn(expected_error, result.message)

    def test_merchant_registration_rejects_missing_character_classes(self):
        for password, expected_error in self.INVALID_PASSWORDS.items():
            with self.subTest(password=password):
                result = register_merchant(
                    business_name="Policy Test Merchant",
                    uen="201932822G",
                    business_type="shopping_net",
                    email="merchant@password-policy.test",
                    phone_num="",
                    password=password,
                    confirm_password=password,
                )

                self.assertFalse(result.success)
                self.assertIn(expected_error, result.message)


if __name__ == "__main__":
    unittest.main()
