"""Exercise the gateway saved-card checkout against an isolated database."""

import os
import sys
import hashlib
import base64
from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("SECRET_KEY", "saved-vault-test-secret")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cryptography.fernet import Fernet  # noqa: E402

os.environ["CARD_VAULT_KEY"] = base64.b64encode(os.urandom(32)).decode()
os.environ.setdefault("CARD_VAULT_FINGERPRINT_KEY", "saved-vault-fingerprint-test-key")
os.environ["BANK_ACCOUNT_VAULT_KEY"] = Fernet.generate_key().decode()
os.environ.setdefault("BANK_ACCOUNT_FINGERPRINT_KEY", "saved-vault-bank-fingerprint-test-key")

from werkzeug.security import generate_password_hash  # noqa: E402

from app import app  # noqa: E402
from control.bank_client import CardNetworkResponse  # noqa: E402
from control.fraud_model_control import FraudModelResult  # noqa: E402
from control.payment_control import (  # noqa: E402
    get_active_vault_card,
    seconds_since_previous_card_transaction,
    vault_card,
)
from database import db  # noqa: E402
from entity.customer import Customer  # noqa: E402
from entity.fraud_assessment import FraudAssessment  # noqa: E402
from entity.merchant import Merchant  # noqa: E402
from entity.merchant_bank_account import MerchantBankAccount  # noqa: E402
from entity.merchant_api_key import MerchantAPIKey  # noqa: E402
from entity.otp import OTP  # noqa: E402
from entity.payment_method import PaymentMethod  # noqa: E402
from entity.transaction import Transaction  # noqa: E402
from entity.user import User  # noqa: E402


def main() -> None:
    with app.app_context():
        db.create_all()
        merchant_user = User(
            email="merchant@vault-test.local",
            password_hash="unused",
            account_status="active",
            role="merchant",
        )
        customer_user = User(
            email="customer@vault-test.local",
            password_hash="unused",
            account_status="active",
            role="customer",
        )
        other_user = User(
            email="other@vault-test.local",
            password_hash="unused",
            account_status="active",
            role="customer",
        )
        db.session.add_all([merchant_user, customer_user, other_user])
        db.session.flush()
        db.session.add_all(
            [
                Merchant(
                    user_id=merchant_user.user_id,
                    uen="TEST-UEN",
                    business_name="Vault Test Merchant",
                    business_type="shopping_net",
                ),
                MerchantBankAccount(
                    merchant_id=merchant_user.user_id,
                    bank_code="BANKA",
                    encrypted_account_number=Fernet(os.environ["BANK_ACCOUNT_VAULT_KEY"].encode())
                    .encrypt(b"A-TEST-ACCOUNT").decode("ascii"),
                    account_number_fingerprint=hashlib.sha256(b"A-TEST-ACCOUNT").hexdigest(),
                    last_four="OUNT", account_holder_name="Test customer",
                    currency="SGD", status="verified", is_default=True,
                ),
                Customer(user_id=customer_user.user_id, full_name="Vault Customer", date_of_birth=date(1991, 3, 8)),
                Customer(user_id=other_user.user_id, full_name="Other Customer", date_of_birth=date(1987, 11, 19)),
                MerchantAPIKey(
                    merchant_id=merchant_user.user_id,
                    client_id="saved-vault-test-client",
                    client_secret_hash=generate_password_hash("saved-vault-test-secret"),
                    scopes=["payments:write", "payments:read"],
                    status="active",
                    expiry_time=datetime.now(UTC).replace(tzinfo=None) + timedelta(days=1),
                ),
                PaymentMethod(
                    method_code="card",
                    method_type="credit_card",
                    provider_name="Simulated Card Network",
                    api_endpoint="test",
                    adapter_key="card",
                    is_active=True,
                ),
            ]
        )
        card = vault_card(
            customer_id=customer_user.user_id,
            pan="4242424242424242",
            exp_month=12,
            exp_year=2030,
        )
        other_card = vault_card(
            customer_id=other_user.user_id,
            pan="4012888888881881",
            exp_month=12,
            exp_year=2030,
        )
        db.session.commit()
        assert get_active_vault_card(
            customer_id=customer_user.user_id, token_id=other_card.token_id
        ) is None
        reference_time = datetime(2026, 1, 1, 12, 0, 0)
        assert seconds_since_previous_card_transaction(
            card, transaction_time=reference_time
        ) == -1
        card.last_transaction_at = reference_time - timedelta(seconds=90)
        assert seconds_since_previous_card_transaction(
            card, transaction_time=reference_time
        ) == 90
        card.last_transaction_at = reference_time + timedelta(seconds=1)
        assert seconds_since_previous_card_transaction(
            card, transaction_time=reference_time
        ) == -1
        card.last_transaction_at = None

        client = app.test_client()
        headers = {
            "X-Client-ID": "saved-vault-test-client",
            "X-Client-Secret": "saved-vault-test-secret",
            "Idempotency-Key": "saved-vault-idempotency-0001",
        }
        created = client.post(
            "/api/v1/payment-intents",
            json={
                "order_reference": "ORDER-VAULT-1",
                "amount": "39.90",
                "currency": "SGD",
                # Cover callbacks saved before the merchant fixed its encoded
                # placeholder generation.
                "return_url": "http://127.0.0.1:8000/payment-return/%7Btransaction_ref%7D",
            },
            headers=headers,
        )
        assert created.status_code == 201, created.get_data(as_text=True)
        transaction_ref = created.get_json()["transaction_ref"]
        transaction = db.session.get(Transaction, transaction_ref)
        assert transaction.settlement_status == "not_started"
        assert transaction.settlement_ref is None
        assert transaction.settled_at is None
        assert transaction.settlement_failure_code is None

        checkout_login = client.get(
            f"/checkout/{transaction_ref}", follow_redirects=True
        )
        checkout_login_html = checkout_login.get_data(as_text=True)
        assert checkout_login.status_code == 200
        assert "Sign in to continue" in checkout_login_html
        assert 'name="context" value="checkout"' in checkout_login_html
        assert "Your portal." not in checkout_login_html

        with client.session_transaction() as browser_session:
            browser_session["user_id"] = customer_user.user_id
            browser_session["role"] = "customer"
            browser_session["email"] = customer_user.email
            browser_session["_authenticated_at"] = datetime.now(UTC).timestamp()
            browser_session["_last_activity_at"] = datetime.now(UTC).timestamp()

        recognised_login = client.get(
            "/login",
            query_string={
                "context": "checkout",
                "next": f"/checkout/{transaction_ref}",
            },
        )
        assert recognised_login.status_code == 302
        assert recognised_login.headers["Location"].endswith(
            f"/checkout/{transaction_ref}"
        )

        checkout = client.get(f"/checkout/{transaction_ref}")
        checkout_html = checkout.get_data(as_text=True)
        assert checkout.status_code == 200
        assert "ending in 4242" in checkout_html
        assert "Paying as" in checkout_html
        assert customer_user.email in checkout_html
        assert "Not you? Sign out" in checkout_html
        assert "4242424242424242" not in checkout_html
        assert card.pan_fingerprint not in checkout_html
        assert 'data-payment-progress' in checkout_html
        assert f'/checkout/{transaction_ref}/progress' in checkout_html
        assert 'Fraud assessment' in checkout_html
        assert 'Card authorisation' in checkout_html
        assert 'Settlement' in checkout_html

        logout_client = app.test_client()
        with logout_client.session_transaction() as logout_session:
            logout_session["user_id"] = customer_user.user_id
            logout_session["role"] = "customer"
            logout_session["email"] = customer_user.email
            logout_session["_authenticated_at"] = datetime.now(UTC).timestamp()
            logout_session["_last_activity_at"] = datetime.now(UTC).timestamp()
            logout_session["_csrf_token"] = "checkout-sign-out-token"
        signed_out = logout_client.post(
            "/logout",
            data={
                "_csrf_token": "checkout-sign-out-token",
                "context": "checkout",
                "next": f"/checkout/{transaction_ref}",
            },
            follow_redirects=True,
        )
        assert signed_out.status_code == 200
        assert "Sign in to continue" in signed_out.get_data(as_text=True)
        with logout_client.session_transaction() as logout_session:
            assert "user_id" not in logout_session

        with client.session_transaction() as browser_session:
            csrf = browser_session["_csrf_token"]
        bank_response = CardNetworkResponse(
            success=True,
            message="Payment settled.",
            decision="approved",
            authorisation_id=1,
            signature_valid=True,
            bank_code="BANKA",
            payment_status="approved",
            settlement_status="settled",
            settlement_ref="SET-TEST",
        )
        real_network = os.getenv("TEST_REAL_CARD_NETWORK") == "1"
        bank_call = nullcontext() if real_network else patch(
            "control.payment_control.request_payment", return_value=bank_response
        )
        with bank_call:
            confirmed = client.post(
                f"/api/v1/payment-intents/{transaction_ref}/confirm",
                data={"_csrf_token": csrf, "vault_token_id": card.token_id},
            )
        assert confirmed.status_code == 200, confirmed.get_data(as_text=True)
        confirmed_html = confirmed.get_data(as_text=True)
        assert f"http://127.0.0.1:8000/payment-return/{transaction_ref}" in confirmed_html
        assert "%7Btransaction_ref%7D" not in confirmed_html
        assert db.session.get(Transaction, transaction_ref).status == "approved"
        assert db.session.get(Transaction, transaction_ref).settlement_status == "settled"
        assert db.session.get(Transaction, transaction_ref).merchant_bank_account_id is not None
        assert db.session.get(Transaction, transaction_ref).seconds_since_previous_transaction == -1
        db.session.refresh(card)
        assert card.last_transaction_at is not None
        first_card_transaction_at = card.last_transaction_at
        if real_network:
            assert db.session.get(Transaction, transaction_ref).bank_authorisation_ref.startswith("BANKA:")

        second_headers = {**headers, "Idempotency-Key": "saved-vault-idempotency-0002"}
        second = client.post(
            "/api/v1/payment-intents",
            json={"order_reference": "ORDER-VAULT-2", "amount": "10.00", "currency": "SGD"},
            headers=second_headers,
        )
        assert second.status_code == 201, second.get_data(as_text=True)
        second_ref = second.get_json()["transaction_ref"]
        pending_result = CardNetworkResponse(
            success=True, message="Payment pending.", decision="approved",
            authorisation_id=2, signature_valid=True, bank_code="BANKA",
            payment_status="pending", settlement_status="pending",
            settlement_ref="SET-SECOND",
        )
        with patch("control.payment_control.request_payment", return_value=pending_result):
            pending_checkout = client.post(
                f"/api/v1/payment-intents/{second_ref}/confirm",
                data={"_csrf_token": csrf, "vault_token_id": card.token_id},
            )
        assert pending_checkout.status_code == 202
        assert db.session.get(Transaction, second_ref).settlement_status == "pending"
        second_gap = db.session.get(
            Transaction, second_ref
        ).seconds_since_previous_transaction
        assert second_gap is not None and second_gap >= 0
        db.session.refresh(card)
        assert card.last_transaction_at >= first_card_transaction_at
        completed_result = CardNetworkResponse(
            success=True, message="Payment settled.", decision="approved",
            authorisation_id=2, signature_valid=True, bank_code="BANKA",
            payment_status="approved", settlement_status="settled",
            settlement_ref="SET-SECOND",
        )
        with patch("control.payment_control.resume_payment", return_value=completed_result):
            reconciled = client.post(f"/api/v1/transactions/{second_ref}/reconcile", headers=headers)
        assert reconciled.status_code == 200, reconciled.get_data(as_text=True)
        assert reconciled.get_json()["settlement_status"] == "settled"
        assert db.session.get(Transaction, second_ref).status == "approved"

        third_headers = {**headers, "Idempotency-Key": "saved-vault-idempotency-0003"}
        third = client.post(
            "/api/v1/payment-intents",
            json={"order_reference": "ORDER-VAULT-3", "amount": "25.00", "currency": "SGD"},
            headers=third_headers,
        )
        third_ref = third.get_json()["transaction_ref"]
        otp_model_result = FraudModelResult(
            risk_score=0.70,
            decision="otp",
            model_name="XGBoost",
            model_version="fraud-v1",
            otp_threshold=0.5595164895057678,
            review_threshold=0.9684829711914062,
            feature_snapshot={
                "category": "shopping_net", "amt": 25.0, "hour": 12,
                "minute": 0, "second": 0, "day_of_week": 1, "month": 10,
                "age": 35, "seconds_since_previous_transaction": 1.0,
            },
        )
        with (
            patch("control.payment_control.score_payment", return_value=otp_model_result),
            patch("boundary.payment_boundary.create_otp", return_value=(True, "OTP successfully issued")),
            patch("control.payment_control.request_payment") as premature_network_call,
        ):
            challenged = client.post(
                f"/api/v1/payment-intents/{third_ref}/confirm",
                data={"_csrf_token": csrf, "vault_token_id": card.token_id},
            )
        assert challenged.status_code == 302
        assert challenged.headers["Location"].endswith(f"/checkout/{third_ref}/otp")
        premature_network_call.assert_not_called()
        assert db.session.get(Transaction, third_ref).status == "requires_otp"
        otp_page = client.get(f"/checkout/{third_ref}/otp")
        assert otp_page.status_code == 200
        assert f'/checkout/{third_ref}/otp/back' in otp_page.get_data(as_text=True)

        active_challenge = OTP(
            user_id=customer_user.user_id,
            tx_ref=third_ref,
            otp_hash=generate_password_hash("123456"),
            expiry_time=datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=3),
            attempts_count=3,
            is_active=True,
        )
        db.session.add(active_challenge)
        db.session.commit()
        backed_out = client.post(
            f"/checkout/{third_ref}/otp/back",
            data={"_csrf_token": csrf},
        )
        assert backed_out.status_code == 302
        assert backed_out.headers["Location"].endswith(f"/checkout/{third_ref}")
        assert db.session.get(Transaction, third_ref).status == "pending"
        db.session.refresh(active_challenge)
        assert active_challenge.is_active is False
        assert client.get(f"/checkout/{third_ref}").status_code == 200

        with patch(
            "boundary.payment_boundary.create_otp",
            return_value=(True, "OTP successfully issued"),
        ):
            challenged_again = client.post(
                f"/api/v1/payment-intents/{third_ref}/confirm",
                data={"_csrf_token": csrf, "vault_token_id": card.token_id},
            )
        assert challenged_again.status_code == 302
        assert challenged_again.headers["Location"].endswith(
            f"/checkout/{third_ref}/otp"
        )
        assert db.session.get(Transaction, third_ref).status == "requires_otp"

        otp_bank_response = CardNetworkResponse(
            success=True, message="Payment settled.", decision="approved",
            authorisation_id=3, signature_valid=True, bank_code="BANKA",
            payment_status="approved", settlement_status="settled",
            settlement_ref="SET-OTP",
        )
        with (
            patch("boundary.payment_boundary.validate_otp", return_value=True),
            patch("control.payment_control.request_payment", return_value=otp_bank_response) as otp_network_call,
        ):
            otp_completed = client.post(
                f"/checkout/{third_ref}/otp",
                data={"_csrf_token": csrf, "otp": "123456"},
                headers={
                    "Accept": "application/json",
                    "X-Requested-With": "payment-progress",
                },
            )
        assert otp_completed.status_code == 200
        assert otp_completed.is_json
        assert otp_completed.get_json()["status"] == "approved"
        assert otp_completed.get_json()["result_url"].endswith(
            f"/checkout/{third_ref}/result"
        )
        otp_network_call.assert_called_once()
        assert db.session.get(Transaction, third_ref).status == "approved"
        assessment_count = db.session.scalar(
            db.select(db.func.count(FraudAssessment.assessment_id)).where(
                FraudAssessment.transaction_ref == third_ref
            )
        )
        assert assessment_count == 1

        live_headers = {**headers, "Idempotency-Key": "saved-vault-idempotency-0004"}
        live_intent = client.post(
            "/api/v1/payment-intents",
            json={"order_reference": "ORDER-LIVE-4", "amount": "18.00", "currency": "SGD"},
            headers=live_headers,
        )
        live_ref = live_intent.get_json()["transaction_ref"]
        live_bank_response = CardNetworkResponse(
            success=True, message="Payment settled.", decision="approved",
            authorisation_id=4, signature_valid=True, bank_code="BANKA",
            payment_status="approved", settlement_status="settled",
            settlement_ref="SET-LIVE-4",
        )
        with patch(
            "control.payment_control.request_payment",
            return_value=live_bank_response,
        ):
            live_confirmed = client.post(
                f"/api/v1/payment-intents/{live_ref}/confirm",
                data={"_csrf_token": csrf, "vault_token_id": card.token_id},
                headers={
                    "Accept": "application/json",
                    "X-Requested-With": "payment-progress",
                },
            )
        assert live_confirmed.status_code == 200
        assert live_confirmed.is_json
        assert live_confirmed.get_json()["status"] == "approved"
        assert live_confirmed.get_json()["result_url"].endswith(
            f"/checkout/{live_ref}/result"
        )
        live_progress = client.get(f"/checkout/{live_ref}/progress")
        assert live_progress.status_code == 200
        assert all(
            state == "complete"
            for state in live_progress.get_json()["steps"].values()
        )
        assert client.get(f"/checkout/{live_ref}/result").status_code == 200
        print("saved vault checkout passed")


if __name__ == "__main__":
    main()
