"""Verify model decisions gate the card-network call and are persisted."""

import base64
import hashlib
import os
import sys
import unittest
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from cryptography.fernet import Fernet
from flask import Flask


os.environ["CARD_VAULT_KEY"] = base64.b64encode(os.urandom(32)).decode()
os.environ["CARD_VAULT_FINGERPRINT_KEY"] = "fraud-flow-card-fingerprint"
os.environ["BANK_ACCOUNT_VAULT_KEY"] = Fernet.generate_key().decode()
os.environ["BANK_ACCOUNT_FINGERPRINT_KEY"] = "fraud-flow-bank-fingerprint"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from control.bank_client import CardNetworkResponse  # noqa: E402
from control.fraud_model_control import (  # noqa: E402
    FraudModelError,
    FraudModelResult,
)
from control.fraud_rule_control import (  # noqa: E402
    evaluate_supplementary_rules,
    save_fraud_rule_configuration,
)
from control.merchant_bank_account_control import _cipher  # noqa: E402
from control.otp_control import hash_otp, validate_otp  # noqa: E402
from control.payment_control import (  # noqa: E402
    _create_fraud_assessment,
    card_payment_progress,
    process_vaulted_card_payment,
    reconcile_card_payment,
    resolve_flagged_card_payment,
    vault_card,
)
from database import db  # noqa: E402
from entity.customer import Customer  # noqa: E402
from entity.fraud_assessment import FraudAssessment  # noqa: E402
from entity.merchant import Merchant  # noqa: E402
from entity.merchant_bank_account import MerchantBankAccount  # noqa: E402
from entity.otp import OTP  # noqa: E402
from entity.payment_method import PaymentMethod  # noqa: E402
from entity.transaction import Transaction  # noqa: E402
from entity.user import User  # noqa: E402


class FraudPaymentFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = Flask("fraud-payment-flow-test")
        cls.app.config.update(
            TESTING=True,
            SECRET_KEY="fraud-payment-flow-secret",
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            SQLALCHEMY_TRACK_MODIFICATIONS=False,
        )
        db.init_app(cls.app)

    def setUp(self):
        self.context = self.app.app_context()
        self.context.push()
        db.drop_all()
        db.create_all()

        merchant_user = User(
            email="fraud-flow-merchant@example.test",
            password_hash="unused",
            account_status="active",
            role="merchant",
        )
        customer_user = User(
            email="fraud-flow-customer@example.test",
            password_hash="unused",
            account_status="active",
            role="customer",
        )
        db.session.add_all([merchant_user, customer_user])
        db.session.flush()
        self.merchant_id = merchant_user.user_id
        self.customer_id = customer_user.user_id
        db.session.add_all([
            Merchant(
                user_id=self.merchant_id,
                uen="FRAUD-FLOW-UEN",
                business_name="Fraud Flow Merchant",
                business_type="shopping_net",
            ),
            Customer(
                user_id=self.customer_id,
                full_name="Fraud Flow Customer",
                date_of_birth=date(1990, 1, 1),
            ),
            MerchantBankAccount(
                merchant_id=self.merchant_id,
                bank_code="BANKA",
                encrypted_account_number=_cipher().encrypt(b"A-FRAUD-FLOW").decode("ascii"),
                account_number_fingerprint=hashlib.sha256(b"A-FRAUD-FLOW").hexdigest(),
                last_four="FLOW",
                account_holder_name="Fraud Flow Merchant",
                currency="SGD",
                status="verified",
                is_default=True,
            ),
        ])
        self.payment_method = PaymentMethod(
            method_code="card",
            method_type="credit_card",
            provider_name="Simulated Card Network",
            api_endpoint="test",
            adapter_key="card",
            is_active=True,
        )
        db.session.add(self.payment_method)
        self.card = vault_card(
            customer_id=self.customer_id,
            pan="4242424242424242",
            exp_month=12,
            exp_year=2030,
        )
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.context.pop()

    def _transaction(self, suffix: str) -> Transaction:
        transaction = Transaction(
            transaction_ref=f"TXN-FRAUD-{suffix}",
            merchant_id=self.merchant_id,
            order_reference=f"ORDER-{suffix}",
            amount=Decimal("39.90"),
            currency="SGD",
            transaction_type="payment",
            status="pending",
            idempotency_key=f"fraud-flow-{suffix}",
            checkout_expires_at=datetime.now(UTC).replace(tzinfo=None)
            + timedelta(minutes=10),
        )
        db.session.add(transaction)
        db.session.commit()
        return transaction

    @staticmethod
    def _model_result(decision: str, score: float) -> FraudModelResult:
        return FraudModelResult(
            risk_score=score,
            decision=decision,
            model_name="XGBoost",
            model_version="fraud-v1",
            otp_threshold=0.55,
            review_threshold=0.95,
            feature_snapshot={
                "category": "shopping_net",
                "amt": 39.9,
                "hour": 12,
                "minute": 0,
                "second": 0,
                "day_of_week": 1,
                "month": 10,
                "age": 36,
                "seconds_since_previous_transaction": -1.0,
            },
        )

    def test_allow_records_assessment_then_calls_network(self):
        transaction = self._transaction("ALLOW")
        network_result = CardNetworkResponse(
            success=True,
            message="Payment settled.",
            decision="approved",
            authorisation_id=1,
            signature_valid=True,
            bank_code="BANKA",
            payment_status="approved",
            settlement_status="settled",
            settlement_ref="SET-ALLOW",
        )
        with (
            patch(
                "control.payment_control.score_payment",
                return_value=self._model_result("allow", 0.10),
            ),
            patch(
                "control.payment_control.request_payment", return_value=network_result
            ) as network_call,
        ):
            result = process_vaulted_card_payment(
                transaction=transaction,
                customer_id=self.customer_id,
                token_id=self.card.token_id,
                payment_method=self.payment_method,
            )
        self.assertTrue(result.success)
        network_call.assert_called_once()
        assessment = db.session.scalar(
            db.select(FraudAssessment).where(
                FraudAssessment.transaction_ref == transaction.transaction_ref
            )
        )
        self.assertEqual(assessment.decision, "allow")
        self.assertAlmostEqual(assessment.risk_score, 0.10)
        progress = card_payment_progress(transaction)
        self.assertEqual(
            progress["steps"],
            {
                "fraud": "complete",
                "authorisation": "complete",
                "settlement": "complete",
                "payment": "complete",
            },
        )

    def test_fraud_model_receives_shifted_singapore_time(self):
        transaction = self._transaction("SINGAPORE-TIME")
        utc_time = datetime(2026, 10, 6, 18, 30, 45)

        with (
            patch("control.payment_control._utc_now_naive", return_value=utc_time),
            patch(
                "control.payment_control.score_payment",
                return_value=self._model_result("allow", 0.10),
            ) as score_call,
        ):
            _create_fraud_assessment(transaction, self.card)

        self.assertEqual(
            score_call.call_args.kwargs["timestamp"],
            datetime(2026, 10, 7, 14, 30, 45),
        )
        self.assertEqual(self.card.last_transaction_at, utc_time)
        assessment = db.session.scalar(
            db.select(FraudAssessment).where(
                FraudAssessment.transaction_ref == transaction.transaction_ref
            )
        )
        self.assertEqual(assessment.feature_snapshot["model_time_shift_hours"], 12)

    def test_otp_records_once_and_calls_network_only_after_verification(self):
        transaction = self._transaction("OTP")
        network_result = CardNetworkResponse(
            success=True,
            message="Payment settled.",
            decision="approved",
            authorisation_id=2,
            signature_valid=True,
            bank_code="BANKA",
            payment_status="approved",
            settlement_status="settled",
            settlement_ref="SET-OTP",
        )
        with (
            patch(
                "control.payment_control.score_payment",
                return_value=self._model_result("otp", 0.70),
            ) as score_call,
            patch("control.payment_control.request_payment") as network_call,
        ):
            challenged = process_vaulted_card_payment(
                transaction=transaction,
                customer_id=self.customer_id,
                token_id=self.card.token_id,
                payment_method=self.payment_method,
            )
            self.assertEqual(challenged.status, "requires_otp")
            network_call.assert_not_called()

            network_call.return_value = network_result
            completed = process_vaulted_card_payment(
                transaction=transaction,
                customer_id=self.customer_id,
                token_id=self.card.token_id,
                payment_method=self.payment_method,
                otp_verified=True,
            )
        self.assertTrue(completed.success)
        network_call.assert_called_once()
        score_call.assert_called_once()
        count = db.session.scalar(
            db.select(db.func.count(FraudAssessment.assessment_id)).where(
                FraudAssessment.transaction_ref == transaction.transaction_ref
            )
        )
        self.assertEqual(count, 1)

    def test_review_is_flagged_without_calling_network(self):
        transaction = self._transaction("REVIEW")
        with (
            patch(
                "control.payment_control.score_payment",
                return_value=self._model_result("review", 0.99),
            ),
            patch("control.payment_control.request_payment") as network_call,
        ):
            result = process_vaulted_card_payment(
                transaction=transaction,
                customer_id=self.customer_id,
                token_id=self.card.token_id,
                payment_method=self.payment_method,
            )
        self.assertEqual(result.status, "flagged")
        self.assertEqual(transaction.failure_code, "fraud_review")
        network_call.assert_not_called()
        progress = card_payment_progress(transaction)
        self.assertEqual(progress["steps"]["fraud"], "complete")
        self.assertEqual(progress["steps"]["payment"], "action_required")

        with patch("control.payment_control.resume_payment") as resume_call:
            reconciled = reconcile_card_payment(transaction.transaction_ref)
        self.assertEqual(reconciled.status, "flagged")
        resume_call.assert_not_called()

    def test_supplementary_rule_escalates_live_model_decision(self):
        configuration = {
            "high-amount": {"enabled": True, "threshold": 100, "action": "otp"},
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
        saved = save_fraud_rule_configuration(
            configuration,
            actor_id=self.merchant_id,
        )
        self.assertIsNotNone(saved)
        transaction = self._transaction("SUPPLEMENTARY-RULE")
        transaction.amount = Decimal("150.00")
        db.session.commit()

        with (
            patch(
                "control.payment_control.score_payment",
                return_value=self._model_result("allow", 0.10),
            ),
            patch("control.payment_control.request_payment") as network_call,
        ):
            result = process_vaulted_card_payment(
                transaction=transaction,
                customer_id=self.customer_id,
                token_id=self.card.token_id,
                payment_method=self.payment_method,
            )

        self.assertEqual(result.status, "requires_otp")
        network_call.assert_not_called()
        assessment = db.session.scalar(
            db.select(FraudAssessment).where(
                FraudAssessment.transaction_ref == transaction.transaction_ref
            )
        )
        self.assertEqual(assessment.decision, "otp")
        self.assertEqual(assessment.feature_snapshot["model_decision"], "allow")
        self.assertEqual(
            assessment.feature_snapshot["supplementary_rules"], ["high-amount"]
        )
        self.assertEqual(
            set(card_payment_progress(transaction)["steps"]),
            {"fraud", "authorisation", "settlement", "payment"},
        )

    def test_all_supplementary_conditions_use_strongest_action(self):
        configuration = {
            "high-amount": {"enabled": True, "threshold": 100, "action": "otp"},
            "rapid-repeat": {"enabled": True, "threshold": 60, "action": "otp"},
            "high-risk-score": {
                "enabled": True,
                "threshold": 5,
                "action": "review",
            },
            "unusual-time": {
                "enabled": True,
                "startTime": "22:00",
                "endTime": "06:00",
                "action": "otp",
            },
        }
        self.assertIsNotNone(
            save_fraud_rule_configuration(
                configuration,
                actor_id=self.merchant_id,
            )
        )
        evaluation = evaluate_supplementary_rules(
            model_decision="allow",
            amount=Decimal("150.00"),
            risk_score=0.10,
            transaction_time=datetime(2026, 10, 20, 23, 30),
            seconds_since_previous_transaction=30,
        )
        self.assertEqual(evaluation.decision, "review")
        self.assertEqual(
            evaluation.triggered_rules,
            (
                "high-amount",
                "rapid-repeat",
                "high-risk-score",
                "unusual-time",
            ),
        )

    def test_live_progress_reads_authorisation_and_settlement_milestones(self):
        transaction = self._transaction("LIVE-PROGRESS")
        with patch(
            "control.payment_control.score_payment",
            return_value=self._model_result("allow", 0.10),
        ):
            _create_fraud_assessment(transaction, self.card)
        transaction.status = "processing"
        db.session.commit()

        network_progress = CardNetworkResponse(
            success=True,
            message="Payment pending.",
            decision="approved",
            authorisation_id=4,
            signature_valid=True,
            bank_code="BANKA",
            payment_status="pending",
            settlement_status="pending",
            settlement_ref="SET-LIVE-PROGRESS",
        )
        with patch(
            "control.payment_control.check_authorisation",
            return_value=network_progress,
        ) as network_check:
            progress = card_payment_progress(transaction)

        self.assertEqual(progress["steps"]["fraud"], "complete")
        self.assertEqual(progress["steps"]["authorisation"], "complete")
        self.assertEqual(progress["steps"]["settlement"], "active")
        self.assertEqual(progress["steps"]["payment"], "pending")
        network_check.assert_called_once_with(transaction.transaction_ref)

    def test_admin_approval_routes_flagged_payment_once(self):
        transaction = self._transaction("REVIEW-APPROVE")
        network_result = CardNetworkResponse(
            success=True,
            message="Payment settled.",
            decision="approved",
            authorisation_id=3,
            signature_valid=True,
            bank_code="BANKA",
            payment_status="approved",
            settlement_status="settled",
            settlement_ref="SET-REVIEW-APPROVE",
        )
        with (
            patch(
                "control.payment_control.score_payment",
                return_value=self._model_result("review", 0.99),
            ),
            patch("control.payment_control.request_payment") as network_call,
        ):
            flagged = process_vaulted_card_payment(
                transaction=transaction,
                customer_id=self.customer_id,
                token_id=self.card.token_id,
                payment_method=self.payment_method,
            )
            self.assertEqual(flagged.status, "flagged")
            network_call.assert_not_called()

            network_call.return_value = network_result
            approved = resolve_flagged_card_payment(
                transaction_ref=transaction.transaction_ref,
                action="approve",
            )
            duplicate = resolve_flagged_card_payment(
                transaction_ref=transaction.transaction_ref,
                action="approve",
            )

        self.assertTrue(approved.success)
        self.assertTrue(approved.review_resolved)
        self.assertEqual(approved.status, "approved")
        self.assertEqual(duplicate.status, "approved")
        self.assertFalse(duplicate.success)
        self.assertFalse(duplicate.review_resolved)
        network_call.assert_called_once()

    def test_admin_rejection_blocks_without_calling_network(self):
        transaction = self._transaction("REVIEW-REJECT")
        with (
            patch(
                "control.payment_control.score_payment",
                return_value=self._model_result("review", 0.99),
            ),
            patch("control.payment_control.request_payment") as network_call,
        ):
            process_vaulted_card_payment(
                transaction=transaction,
                customer_id=self.customer_id,
                token_id=self.card.token_id,
                payment_method=self.payment_method,
            )
            rejected = resolve_flagged_card_payment(
                transaction_ref=transaction.transaction_ref,
                action="reject",
            )
            duplicate = resolve_flagged_card_payment(
                transaction_ref=transaction.transaction_ref,
                action="approve",
            )

        self.assertEqual(rejected.status, "blocked")
        self.assertTrue(rejected.review_resolved)
        self.assertEqual(transaction.failure_code, "fraud_review_rejected")
        self.assertEqual(duplicate.status, "blocked")
        network_call.assert_not_called()

    def test_model_failure_stops_before_network(self):
        transaction = self._transaction("ERROR")
        with (
            patch(
                "control.payment_control.score_payment",
                side_effect=FraudModelError("test failure"),
            ),
            patch("control.payment_control.request_payment") as network_call,
        ):
            result = process_vaulted_card_payment(
                transaction=transaction,
                customer_id=self.customer_id,
                token_id=self.card.token_id,
                payment_method=self.payment_method,
            )
        self.assertEqual(result.status, "unknown")
        self.assertEqual(transaction.failure_code, "fraud_model_unavailable")
        network_call.assert_not_called()

    def test_transaction_otp_cannot_be_used_as_registration_otp(self):
        db.session.add(OTP(
            user_id=self.customer_id,
            tx_ref="TXN-SPECIFIC-OTP",
            otp_hash=hash_otp("123456"),
            expiry_time=datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=3),
            attempts_count=3,
            is_active=True,
        ))
        db.session.commit()
        self.assertFalse(validate_otp(self.customer_id, "123456"))
        self.assertTrue(
            validate_otp(
                self.customer_id, "123456", tx_ref="TXN-SPECIFIC-OTP"
            )
        )


if __name__ == "__main__":
    unittest.main()
