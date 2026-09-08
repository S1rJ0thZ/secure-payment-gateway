"""Seed Simulated Bank B with independent demo customers and accounts.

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

BANKS = [('BANKB', 'Simulated Bank B')]

CUSTOMERS = [
    ('B-CUST-000001', 'Marcus Lee', 'marcus.lee@bankb.test', '81112222', '1996-06-18', 'active'),
    ('B-CUST-000002', 'Chloe Wong', 'chloe.wong@bankb.test', '82223333', '2001-02-09', 'active'),
    ('B-CUST-000003', 'Daniel Goh', 'daniel.goh@bankb.test', '83334444', '1995-12-30', 'active'),
    ('B-CUST-000004', 'Alice Tan', 'alice.tan@bankb.test', '91234567', '1999-04-12', 'active')
]

ACCOUNTS = [
    ('B-CUST-000001', 'B20000000001', 'savings', Decimal('1800.00'), 'SGD', 'active'),
    ('B-CUST-000002', 'B20000000002', 'savings', Decimal('25.00'), 'SGD', 'active'),
    ('B-CUST-000003', 'B20000000003', 'current', Decimal('3200.00'), 'SGD', 'frozen'),
    ('B-CUST-000004', 'B20000000004', 'savings', Decimal('600.00'), 'USD', 'active')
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
    bank = db.session.execute(select(SimulatedBank).where(SimulatedBank.bank_code == 'BANKB')).scalar_one_or_none()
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
