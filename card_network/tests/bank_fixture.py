"""Isolated real bank HTTP process used only by the network integration tests."""

import os
import sys
from decimal import Decimal
from pathlib import Path

letter, port, db_path = sys.argv[1:]
os.environ["BANK_DATABASE_URL"] = "sqlite:///" + Path(db_path).as_posix()
os.environ["SECRET_KEY"] = "fixture-secret"
os.environ["BANK_SIGNING_KEY"] = "fixture-signing-" + letter
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / f"simulated_bank_{letter.lower()}"))

from app import create_app
from database import db
from entity.simulated_bank import SimulatedBank, SimulatedBankAccount, SimulatedBankCustomer
from werkzeug.security import generate_password_hash
from werkzeug.serving import make_server

app = create_app()
with app.app_context():
    db.create_all()
    bank = SimulatedBank(bank_code="BANK" + letter, bank_name="Test bank", status="active",
                         api_key_hash=generate_password_hash("fixture-api-" + letter))
    db.session.add(bank)
    db.session.flush()
    customer = SimulatedBankCustomer(customer_reference="TEST-0001", full_name="Test customer", status="active")
    db.session.add(customer)
    db.session.flush()
    pan = {"A": "4242424242424242", "B": "5555555555554444", "C": "4000000000000002"}[letter]
    db.session.add(SimulatedBankAccount(customer_id=customer.customer_id,
        account_number=letter + "-TEST-ACCOUNT", card_number_hash=generate_password_hash(pan),
        balance=Decimal("500.00"), currency="SGD", status="active", account_type="savings"))
    db.session.commit()
make_server("127.0.0.1", int(port), app).serve_forever()
