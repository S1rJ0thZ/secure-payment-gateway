"""Exercise the exported fraud model through its runtime-only controller."""

import os
import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path


os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from control.fraud_model_control import (  # noqa: E402
    EXPECTED_FEATURE_ORDER,
    FraudModelError,
    load_fraud_model,
    score_payment,
)


class FraudModelControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle = load_fraud_model(force_reload=True)

    def test_loads_expected_xgboost_bundle(self):
        self.assertEqual(self.bundle["model_name"], "XGBoost")
        self.assertEqual(tuple(self.bundle["feature_order"]), EXPECTED_FEATURE_ORDER)

    def test_scores_one_payment_and_returns_exported_metadata(self):
        result = score_payment(
            timestamp=datetime(2026, 10, 6, 14, 25, 10, tzinfo=UTC),
            category="shopping_net",
            amount=39.90,
            customer_age=24,
            seconds_since_previous_transaction=300,
        )
        self.assertGreaterEqual(result.risk_score, 0)
        self.assertLessEqual(result.risk_score, 1)
        self.assertIn(result.decision, {"allow", "otp", "review"})
        self.assertEqual(result.model_version, self.bundle["model_version"])
        self.assertEqual(
            tuple(result.feature_snapshot), EXPECTED_FEATURE_ORDER
        )
        self.assertEqual(result.feature_snapshot["day_of_week"], 1)

    def test_rejects_unknown_category_before_prediction(self):
        with self.assertRaises(FraudModelError):
            score_payment(
                timestamp=datetime(2026, 10, 6, 14, 25, 10),
                category="religious",
                amount=39.90,
                customer_age=24,
                seconds_since_previous_transaction=-1,
            )


if __name__ == "__main__":
    unittest.main()
