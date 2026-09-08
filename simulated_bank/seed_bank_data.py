"""Create simulated banks and accounts for development and demonstration.

Run with:  python seed_bank_data.py

Prints the generated API keys once. They are stored only as hashes, so record
them when they are shown, then put the one for your chosen bank into
VeloraGate's .env as BANK_API_KEY.
"""

import secrets
from decimal import Decimal

from sqlalchemy import select
from werkzeug.security import generate_password_hash

from app import app
from database import db
from entity.simulated_bank import SimulatedBank, SimulatedBankAccount


BANKS = [
    ("SIMDBS", "Simulated DBS Bank"),
    ("SIMUOB", "Simulated UOB Bank"),
    ("SIMOCBC", "Simulated OCBC Bank"),
]

# Demonstration accounts, chosen to cover the decline paths as well as the
# approval path so every branch can be shown during the presentation.
ACCOUNTS = [
    ("SIM0000000001", "4242424242424242", "Alice Tan", "alice@example.com", Decimal("1000.00"), "SGD", "active"),
    ("SIM0000000002", "4000000000000002", "Bharath Kumar", "bharath@example.com", Decimal("50.00"), "SGD", "active"),
    ("SIM0000000003", "4000000000000069", "Chloe Lim", "chloe@example.com", Decimal("2500.00"), "SGD", "frozen"),
    ("SIM0000000004", "4012888888881881", "Daniel Ong", "daniel@example.com", Decimal("800.00"), "USD", "active"),
]


def seed_banks() -> dict[str, str]:
    """Create the simulated banks, returning their plaintext API keys."""
    issued: dict[str, str] = {}

    for code, name in BANKS:
        existing = db.session.execute(
            select(SimulatedBank).where(SimulatedBank.bank_code == code)
        ).scalar_one_or_none()
        if existing is not None:
            print(f"Bank {code} already exists, skipping.")
            continue

        api_key = secrets.token_urlsafe(24)
        db.session.add(
            SimulatedBank(
                bank_code=code,
                bank_name=name,
                api_key_hash=generate_password_hash(api_key),
                status="active",
            )
        )
        issued[code] = api_key

    db.session.commit()
    return issued


def seed_accounts() -> None:
    """Create demonstration accounts at the first simulated bank."""
    bank = db.session.execute(
        select(SimulatedBank).order_by(SimulatedBank.bank_id)
    ).scalars().first()
    if bank is None:
        print("No simulated banks exist, nothing to attach accounts to.")
        return

    created = 0
    for number, test_card, holder, email, balance, currency, status in ACCOUNTS:
        existing = db.session.execute(
            select(SimulatedBankAccount).where(
                SimulatedBankAccount.account_number == number
            )
        ).scalar_one_or_none()
        if existing is not None:
            if not existing.card_number_hash:
                existing.card_number_hash = generate_password_hash(test_card)
            continue

        db.session.add(
            SimulatedBankAccount(
                bank_id=bank.bank_id,
                account_number=number,
                card_number_hash=generate_password_hash(test_card),
                account_holder_name=holder,
                account_holder_email=email,
                balance=balance,
                currency=currency,
                status=status,
            )
        )
        created += 1

    db.session.commit()
    print(f"Created {created} simulated bank account(s) at {bank.bank_name}.")
    print("\nDemonstration accounts:")
    print("  4242 4242 4242 4242  Alice Tan       1000.00 SGD  active  approves normally")
    print("  4000 0000 0000 0002  Bharath Kumar     50.00 SGD  active  triggers insufficient_funds")
    print("  4000 0000 0000 0069  Chloe Lim       2500.00 SGD  frozen  triggers account_not_active")
    print("  4012 8888 8888 1881  Daniel Ong       800.00 USD  active  triggers currency_mismatch")


def main() -> None:
    with app.app_context():
        db.create_all()
        issued = seed_banks()
        seed_accounts()

    if issued:
        print("\nRecord these API keys now, they are not stored in plaintext:")
        for code, key in issued.items():
            print(f"  {code}  {key}")


if __name__ == "__main__":
    main()
