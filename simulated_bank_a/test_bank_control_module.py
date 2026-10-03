"""Bank A settlement operations against an isolated in-memory database."""

import os
import sys
import unittest
from decimal import Decimal
from pathlib import Path

from werkzeug.security import generate_password_hash

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ["BANK_DATABASE_URL"] = "sqlite:///:memory:"
os.environ["BANK_SIGNING_KEY"] = "bank-a-control-test-key"
os.environ["SECRET_KEY"] = "bank-a-control-secret"

from app import create_app  # noqa: E402
from database import db  # noqa: E402
from entity.simulated_bank import (  # noqa: E402
    BankAuthorisation, BankCredit, BankDebit, BankReversal,
    SimulatedBank, SimulatedBankAccount, SimulatedBankCustomer,
)


class BankSettlementTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        db.session.add(SimulatedBank(bank_code="BANKA", bank_name="Bank A",
                                     api_key_hash=generate_password_hash("test-api-key"), status="active"))
        customer = SimulatedBankCustomer(customer_reference="A-CUST-TEST", full_name="Test Customer")
        db.session.add(customer)
        db.session.flush()
        issuer = SimulatedBankAccount(customer_id=customer.customer_id,
                                      account_number="A-ISSUER-TEST", balance=Decimal("50.00"),
                                      currency="SGD", status="active")
        acquirer = SimulatedBankAccount(customer_id=customer.customer_id,
                                        account_number="A-ACQUIRER-TEST", balance=Decimal("5.00"),
                                        currency="SGD", status="active")
        db.session.add_all([issuer, acquirer])
        db.session.flush()
        auth = BankAuthorisation(account_id=issuer.account_id, transaction_ref="TXN-A-TEST",
                                 idempotency_key="IDEM-A-TEST", amount=Decimal("10.00"),
                                 currency="SGD", decision="approved", signature="test-signature")
        db.session.add(auth)
        db.session.commit()
        self.issuer_id, self.acquirer_id, self.auth_id = (
            issuer.account_id, acquirer.account_id, auth.authorisation_id)
        self.client = self.app.test_client()
        self.headers = {"X-Bank-Code": "BANKA", "X-Bank-Api-Key": "test-api-key"}

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.context.pop()

    def test_debit_replay_and_reversal_change_balance_once(self):
        ref = "SET-A-TEST-001"
        debit = dict(debit_op_key=ref + "-debit", settlement_ref=ref,
                     authorisation_id=self.auth_id, amount="10.00", currency="SGD")
        first = self.client.post("/api/bank/accounts/debits", json=debit, headers=self.headers)
        self.assertEqual(first.get_json()["status"], "completed")
        self.assertEqual(self.client.post("/api/bank/accounts/debits", json=debit,
                                          headers=self.headers).get_json(), first.get_json())
        self.assertEqual(db.session.get(SimulatedBankAccount, self.issuer_id).balance, Decimal("40.00"))
        self.assertEqual(db.session.query(BankDebit).count(), 1)
        reversal = dict(reversal_op_key=ref + "-reversal", settlement_ref=ref,
                        debit_id=first.get_json()["debit_id"], amount="10.00", currency="SGD")
        undone = self.client.post("/api/bank/accounts/payment-reversals", json=reversal,
                                  headers=self.headers)
        self.assertEqual(undone.get_json()["status"], "completed")
        self.assertEqual(self.client.post("/api/bank/accounts/payment-reversals", json=reversal,
                                          headers=self.headers).get_json(), undone.get_json())
        self.assertEqual(db.session.get(SimulatedBankAccount, self.issuer_id).balance, Decimal("50.00"))
        self.assertEqual(db.session.query(BankReversal).count(), 1)

    def test_credit_replay_and_changed_parameters(self):
        ref = "SET-A-TEST-002"
        credit = dict(credit_op_key=ref + "-credit", settlement_ref=ref,
                      acquirer_account_number="A-ACQUIRER-TEST", amount="10.00", currency="SGD")
        first = self.client.post("/api/bank/accounts/credits", json=credit, headers=self.headers)
        self.assertEqual(first.get_json()["status"], "completed")
        self.assertEqual(self.client.post("/api/bank/accounts/credits", json=credit,
                                          headers=self.headers).get_json(), first.get_json())
        changed = self.client.post("/api/bank/accounts/credits",
                                   json={**credit, "amount": "11.00"}, headers=self.headers)
        self.assertEqual(changed.status_code, 409)
        self.assertEqual(db.session.get(SimulatedBankAccount, self.acquirer_id).balance, Decimal("15.00"))
        self.assertEqual(db.session.query(BankCredit).count(), 1)


if __name__ == "__main__":
    unittest.main()
