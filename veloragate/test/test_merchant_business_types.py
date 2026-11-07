"""Verify merchant business types stay aligned with the fraud model."""

import json
import os
import sys
import unittest
from pathlib import Path


os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ.setdefault("SECRET_KEY", "merchant-business-type-test-secret")
PROJECT_ROOT = Path(__file__).resolve().parents[1]
REPOSITORY_ROOT = PROJECT_ROOT.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app import app  # noqa: E402
from control.merchant_category_control import (  # noqa: E402
    MERCHANT_BUSINESS_TYPE_LABELS,
    MERCHANT_BUSINESS_TYPE_VALUES,
)
from control.registration_control import register_merchant  # noqa: E402


class MerchantBusinessTypeTests(unittest.TestCase):
    def test_values_match_non_pos_model_categories(self):
        metadata = json.loads(
            (REPOSITORY_ROOT / "machine_learning/models/fraud_model_metadata.json")
            .read_text(encoding="utf-8")
        )
        expected = {
            category
            for category in metadata["known_categories"]
            if not category.endswith("_pos")
        }
        self.assertEqual(MERCHANT_BUSINESS_TYPE_VALUES, expected)
        self.assertEqual(MERCHANT_BUSINESS_TYPE_LABELS["grocery_net"], "Grocery")

    def test_registration_form_uses_readable_dropdown(self):
        response = app.test_client().get("/register/merchant")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn('<select class="input" id="m-type"', html)
        self.assertIn('value="grocery_net"', html)
        self.assertIn(">Grocery</option>", html)
        self.assertNotIn('value="grocery_pos"', html)
        self.assertNotIn('value="misc_pos"', html)
        self.assertNotIn('value="shopping_pos"', html)

    def test_server_rejects_a_business_type_outside_the_model(self):
        result = register_merchant(
            business_name="Example Merchant",
            uen="201932822G",
            business_type="religious",
            email="merchant@example.test",
            phone_num="",
            password="Correct-horse-battery-staple1!",
            confirm_password="Correct-horse-battery-staple1!",
        )
        self.assertFalse(result.success)
        self.assertEqual(result.message, "Select a valid business type.")


if __name__ == "__main__":
    unittest.main()
