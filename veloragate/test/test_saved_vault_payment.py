"""Exercise the gateway saved-card checkout against an isolated database."""

import os
import sys
import hashlib
import base64
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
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
from control.payment_control import get_active_vault_card, vault_card  # noqa: E402
from database import db  # noqa: E402
from entity.customer import Customer  # noqa: E402
from entity.merchant import Merchant  # noqa: E402
from entity.merchant_bank_account import MerchantBankAccount  # noqa: E402
from entity.merchant_api_key import MerchantAPIKey  # noqa: E402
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
                    business_type="test",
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
                Customer(user_id=customer_user.user_id, full_name="Vault Customer"),
                Customer(user_id=other_user.user_id, full_name="Other Customer"),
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

        with client.session_transaction() as browser_session:
            browser_session["user_id"] = customer_user.user_id
            browser_session["role"] = "customer"
            browser_session["email"] = customer_user.email

        checkout = client.get(f"/checkout/{transaction_ref}")
        checkout_html = checkout.get_data(as_text=True)
        assert checkout.status_code == 200
        assert "ending in 4242" in checkout_html
        assert "4242424242424242" not in checkout_html
        assert card.pan_fingerprint not in checkout_html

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
        print("saved vault checkout passed")


if __name__ == "__main__":
    main()
