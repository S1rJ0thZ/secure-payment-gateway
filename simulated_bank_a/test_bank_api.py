import os
from decimal import Decimal

os.environ.setdefault("BANK_DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-local-runs")
os.environ.setdefault("BANK_SIGNING_KEY", "test-bank-signing-key")

from werkzeug.security import generate_password_hash  # noqa: E402

from app import create_app  # noqa: E402
from control.bank_control import (  # noqa: E402
    authenticate_client as authenticate_bank,
    Authorisation,
    Signature,
)
from database import db  # noqa: E402
from entity.simulated_bank import (  # noqa: E402
    SimulatedBank,
    SimulatedBankAccount,
    SimulatedBankCustomer,
)


def authorise_payment(*, account_number, **kwargs):
    return Authorisation.authorise_payment(card_number=account_number, **kwargs)


lookup_authorisation = Authorisation.lookup_authorisation
verify_signature = Signature.verify_signature


PASSED = 0
FAILED = 0


def check(label: str, condition: bool) -> None:
    global PASSED, FAILED

    if condition:
        PASSED += 1
        print(f"  PASS  {label}")
    else:
        FAILED += 1
        print(f"  FAIL  {label}")


def seed():
    bank = SimulatedBank(
        bank_code="SIMBANK1",
        bank_name="Simulated Bank One",
        api_key_hash=generate_password_hash("test-api-key"),
        status="active",
    )

    db.session.add(bank)
    db.session.flush()

    customer = SimulatedBankCustomer(
        customer_reference="TEST-CUST-000001",
        full_name="Alice Tan",
        email="alice@example.com",
        phone_number="91234567",
        status="active",
    )

    db.session.add(customer)
    db.session.flush()

    account = SimulatedBankAccount(
        customer_id=customer.customer_id,
        account_number="SIM0000000001",
        account_type="savings",
        balance=Decimal("500.00"),
        currency="SGD",
        status="active",
    )

    db.session.add(account)
    db.session.commit()

    return bank, customer, account


def main() -> None:
    app = create_app()

    with app.app_context():
        db.create_all()

        bank, customer, account = seed()

        print("\nIndependence from VeloraGate")

        table_names = set(db.metadata.tables.keys())

        check(
            "bank schema contains no VeloraGate tables",
            not table_names & {"users", "customers", "merchants", "admins"},
        )

        check(
            "only bank tables are defined",
            table_names
            == {
                "simulated_bank_details",
                "simulated_bank_customers",
                "simulated_bank_accounts",
                "bank_authorisations",
                "bank_debits",
                "bank_reversals",
                "bank_credits",
                "bank_operation_results",
            },
        )

        print("\nAuthentication")

        check(
            "valid credentials authenticate",
            authenticate_bank("SIMBANK1", "test-api-key") is not None,
        )

        check(
            "wrong api key rejected",
            authenticate_bank("SIMBANK1", "wrong-key") is None,
        )

        check(
            "unknown bank code rejected",
            authenticate_bank("NOPE", "test-api-key") is None,
        )

        print("\nApproved payment")

        result = authorise_payment(
            bank=bank,
            account_number="SIM0000000001",
            transaction_ref="TXN-000001",
            idempotency_key="IDEM-000001",
            raw_amount="100.00",
        )

        check(
            "approved",
            result.decision == "approved",
        )

        check(
            "approval leaves balance unchanged at 500.00",
            db.session.get(
                SimulatedBankAccount,
                account.account_id,
            ).balance
            == Decimal("500.00"),
        )

        check(
            "signature verifies",
            verify_signature(
                transaction_ref="TXN-000001",
                amount=Decimal("100.00"),
                currency="SGD",
                decision="approved",
                signature=result.signature,
            ),
        )

        print("\nIdempotency")

        replay = authorise_payment(
            bank=bank,
            account_number="SIM0000000001",
            transaction_ref="TXN-000001",
            idempotency_key="IDEM-000001",
            raw_amount="100.00",
        )

        check(
            "replay returns same decision and authorisation reference",
            replay.decision == "approved"
            and replay.authorisation_id == result.authorisation_id,
        )

        check(
            "replay leaves balance unchanged",
            db.session.get(
                SimulatedBankAccount,
                account.account_id,
            ).balance
            == Decimal("500.00"),
        )

        print("\nDecline paths")

        insufficient = authorise_payment(
            bank=bank,
            account_number="SIM0000000001",
            transaction_ref="TXN-000002",
            idempotency_key="IDEM-000002",
            raw_amount="10000.00",
        )

        check(
            "insufficient funds declined",
            insufficient.decline_reason == "insufficient_funds",
        )

        check(
            "balance unchanged after decline",
            db.session.get(
                SimulatedBankAccount,
                account.account_id,
            ).balance
            == Decimal("500.00"),
        )

        missing = authorise_payment(
            bank=bank,
            account_number="DOES-NOT-EXIST",
            transaction_ref="TXN-000003",
            idempotency_key="IDEM-000003",
            raw_amount="10.00",
        )

        check(
            "unknown account declined",
            missing.decline_reason == "account_not_found",
        )

        mismatch = authorise_payment(
            bank=bank,
            account_number="SIM0000000001",
            transaction_ref="TXN-000004",
            idempotency_key="IDEM-000004",
            raw_amount="10.00",
            currency="USD",
        )

        check(
            "currency mismatch declined",
            mismatch.decline_reason == "currency_mismatch",
        )

        frozen = SimulatedBankAccount(
            customer_id=customer.customer_id,
            account_number="SIM0000000009",
            account_type="savings",
            balance=Decimal("900.00"),
            currency="SGD",
            status="frozen",
        )

        db.session.add(frozen)
        db.session.commit()

        frozen_result = authorise_payment(
            bank=bank,
            account_number="SIM0000000009",
            transaction_ref="TXN-000011",
            idempotency_key="IDEM-000011",
            raw_amount="10.00",
        )

        check(
            "frozen account declined",
            frozen_result.decline_reason == "account_not_active",
        )

        print("\nInput validation")

        check(
            "negative amount rejected",
            authorise_payment(
                bank=bank,
                account_number="SIM0000000001",
                transaction_ref="TXN-000005",
                idempotency_key="IDEM-000005",
                raw_amount="-5.00",
            ).success
            is False,
        )

        check(
            "zero amount rejected",
            authorise_payment(
                bank=bank,
                account_number="SIM0000000001",
                transaction_ref="TXN-000006",
                idempotency_key="IDEM-000006",
                raw_amount="0",
            ).success
            is False,
        )

        check(
            "non numeric amount rejected",
            authorise_payment(
                bank=bank,
                account_number="SIM0000000001",
                transaction_ref="TXN-000007",
                idempotency_key="IDEM-000007",
                raw_amount="abc",
            ).success
            is False,
        )

        check(
            "three decimal places rejected",
            authorise_payment(
                bank=bank,
                account_number="SIM0000000001",
                transaction_ref="TXN-000008",
                idempotency_key="IDEM-000008",
                raw_amount="10.005",
            ).success
            is False,
        )

        check(
            "bad transaction ref rejected",
            authorise_payment(
                bank=bank,
                account_number="SIM0000000001",
                transaction_ref="!!",
                idempotency_key="IDEM-000009",
                raw_amount="10.00",
            ).success
            is False,
        )

        print("\nTamper detection")

        check(
            "altered amount fails verification",
            not verify_signature(
                transaction_ref="TXN-000001",
                amount=Decimal("999.00"),
                currency="SGD",
                decision="approved",
                signature=result.signature,
            ),
        )

        print("\nLookup")

        found = lookup_authorisation("TXN-000001")

        check(
            "authorisation retrievable",
            found is not None and found.decision == "approved",
        )

        check(
            "unknown ref returns none",
            lookup_authorisation("TXN-999999") is None,
        )

        print("\nHTTP endpoints")

        client = app.test_client()

        headers = {
            "X-Bank-Code": "SIMBANK1",
            "X-Bank-Api-Key": "test-api-key",
        }

        check(
            "health endpoint ok",
            client.get("/api/bank/health").status_code == 200,
        )

        check(
            "missing credentials rejected",
            client.post(
                "/api/bank/authorise",
                json={},
            ).status_code
            == 401,
        )

        http_result = client.post(
            "/api/bank/authorise",
            json={
                "card_number": "SIM0000000001",
                "transaction_ref": "TXN-000010",
                "idempotency_key": "IDEM-000010",
                "amount": "25.00",
            },
            headers=headers,
        )

        check(
            "authorise endpoint approves",
            http_result.status_code == 200
            and http_result.get_json()["decision"] == "approved",
        )

        db.session.refresh(account)
        check(
            "authorise endpoint leaves persisted balance unchanged",
            account.balance == Decimal("500.00"),
        )

        status_result = client.get(
            "/api/bank/authorisation/TXN-000010",
            headers=headers,
        )

        check(
            "status endpoint returns decision",
            status_result.status_code == 200
            and status_result.get_json()["decision"] == "approved",
        )

        check(
            "unknown ref returns 404",
            client.get(
                "/api/bank/authorisation/TXN-999999",
                headers=headers,
            ).status_code
            == 404,
        )

    print(f"\n{PASSED} passed, {FAILED} failed")

    raise SystemExit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
