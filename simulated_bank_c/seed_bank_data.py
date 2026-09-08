"""Seed Simulated Bank C with independent demo customers and accounts.

Run with: python seed_bank_data.py
"""

import secrets
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from werkzeug.security import generate_password_hash

from app import app
from database import db
from entity.simulated_bank import SimulatedBank, SimulatedBankAccount, SimulatedBankCustomer

BANKS = [('BANKC', 'Simulated Bank C')]

CUSTOMERS = [
    ('C-CUST-000001', 'Ethan Tan', 'ethan.tan@bankc.test', '87776666', '1998-09-21', 'active'),
    ('C-CUST-000002', 'Nur Aisyah', 'nur.aisyah@bankc.test', '86665555', '2000-05-14', 'active'),
    ('C-CUST-000003', 'Benjamin Koh', 'benjamin.koh@bankc.test', '85554444', '1997-03-07', 'active'),
    ('C-CUST-000004', 'Sarah Ng', 'sarah.ng@bankc.test', '93456789', '2000-01-15', 'active')
]

ACCOUNTS = [
    ('C-CUST-000001', 'C30000000001', 'savings', Decimal('2200.00'), 'SGD', 'active'),
    ('C-CUST-000002', 'C30000000002', 'savings', Decimal('40.00'), 'SGD', 'active'),
    ('C-CUST-000003', 'C30000000003', 'current', Decimal('1500.00'), 'SGD', 'frozen'),
    ('C-CUST-000004', 'C30000000004', 'savings', Decimal('900.00'), 'USD', 'active')
]


def seed_banks() -> dict[str, str]:
    issued: dict[str, str] = {}
    for code, name in BANKS:
        existing = db.session.execute(select(SimulatedBank).where(SimulatedBank.bank_code == code)).scalar_one_or_none()
        if existing is not None:
            print(f"Bank {code} already exists, skipping bank creation.")
            continue
        api_key = secrets.token_urlsafe(24)
        db.session.add(SimulatedBank(bank_code=code, bank_name=name, api_key_hash=generate_password_hash(api_key), status="active"))
        issued[code] = api_key
    db.session.commit()
    return issued


def seed_customers_and_accounts() -> None:
    bank = db.session.execute(select(SimulatedBank).where(SimulatedBank.bank_code == 'BANKC')).scalar_one_or_none()
    if bank is None:
        print("Bank does not exist; nothing to seed.")
        return

    customers_by_ref = {}
    created_customers = 0
    for ref, name, email, phone, dob, status in CUSTOMERS:
        customer = db.session.execute(
            select(SimulatedBankCustomer).where(
                SimulatedBankCustomer.bank_id == bank.bank_id,
                SimulatedBankCustomer.customer_reference == ref,
            )
        ).scalar_one_or_none()
        if customer is None:
            customer = SimulatedBankCustomer(
                bank_id=bank.bank_id, customer_reference=ref, full_name=name, email=email,
                phone_number=phone, date_of_birth=date.fromisoformat(dob), status=status,
            )
            db.session.add(customer)
            db.session.flush()
            created_customers += 1
        customers_by_ref[ref] = customer

    created_accounts = 0
    for customer_ref, number, account_type, balance, currency, status in ACCOUNTS:
        existing = db.session.execute(select(SimulatedBankAccount).where(SimulatedBankAccount.account_number == number)).scalar_one_or_none()
        if existing is not None:
            continue
        customer = customers_by_ref[customer_ref]
        db.session.add(SimulatedBankAccount(
            bank_id=bank.bank_id, customer_id=customer.customer_id, account_number=number,
            account_type=account_type, balance=balance, currency=currency, status=status,
        ))
        created_accounts += 1

    db.session.commit()
    print(f"Created {created_customers} customer(s) and {created_accounts} account(s) at {bank.bank_name}.")
    print("Customer uniqueness is based on customer_reference within this bank; email/phone are not primary identifiers.")


def main() -> None:
    with app.app_context():
        db.create_all()
        issued = seed_banks()
        seed_customers_and_accounts()
    if issued:
        print("\nRecord this API key now; it is stored only as a hash:")
        for code, key in issued.items():
            print(f"  {code}  {key}")


if __name__ == "__main__":
    main()
