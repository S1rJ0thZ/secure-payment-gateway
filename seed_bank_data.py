"""Create simulated banks and test accounts for development and demonstration.

Run with:  python seed_bank_data.py

Prints the generated API keys once. They are stored only as hashes, so record
them when they are shown.
"""

import secrets
from decimal import Decimal

from sqlalchemy import select
from werkzeug.security import generate_password_hash

from app import app
from database import db
from entity.simulated_bank import SimulatedBank, SimulatedBankAccount
from entity.user import User


BANKS = [
    ("SIMDBS", "Simulated DBS Bank"),
    ("SIMUOB", "Simulated UOB Bank"),
    ("SIMOCBC", "Simulated OCBC Bank"),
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
    """Give every customer an account at the first simulated bank."""
    bank = db.session.execute(
        select(SimulatedBank).order_by(SimulatedBank.bank_id)
    ).scalars().first()
    if bank is None:
        print("No simulated banks exist, nothing to attach accounts to.")
        return

    customers = db.session.execute(
        select(User).where(User.role == "customer")
    ).scalars().all()

    if not customers:
        print("No customer accounts found. Create one first with test_create_account.py.")
        return

    created = 0
    for customer in customers:
        existing = db.session.execute(
            select(SimulatedBankAccount).where(
                SimulatedBankAccount.user_id == customer.user_id,
                SimulatedBankAccount.bank_id == bank.bank_id,
            )
        ).scalar_one_or_none()
        if existing is not None:
            continue

        db.session.add(
            SimulatedBankAccount(
                bank_id=bank.bank_id,
                user_id=customer.user_id,
                account_number=f"SIM{customer.user_id:010d}",
                balance=Decimal("1000.00"),
                currency="SGD",
                status="active",
            )
        )
        created += 1

    db.session.commit()
    print(f"Created {created} simulated bank account(s) at {bank.bank_name}.")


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
