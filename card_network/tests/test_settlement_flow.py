"""End-to-end settlement tests using isolated bank HTTP processes and SQLite."""

import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import requests

from card_network.app import create_app


ROOT = Path(__file__).resolve().parents[2]
CARDS = {"A": "4242424242424242", "B": "5555555555554444", "C": "4000000000000002"}


class SettlementFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.banks = {}
        cls.paths = {}
        cls.processes = []
        try:
            for letter, pan in CARDS.items():
                with socket.socket() as sock:
                    sock.bind(("127.0.0.1", 0))
                    port = sock.getsockname()[1]
                path = Path(cls.temp.name) / f"bank-{letter}.sqlite3"
                cls.paths[letter] = path
                log = open(Path(cls.temp.name) / f"bank-{letter}.log", "w+")
                process = subprocess.Popen(
                    [sys.executable, str(Path(__file__).with_name("bank_fixture.py")),
                     letter, str(port), str(path)], cwd=ROOT, stdout=log, stderr=log)
                cls.processes.append((process, log))
                url = f"http://127.0.0.1:{port}/api/bank"
                deadline = time.monotonic() + 15
                while True:
                    try:
                        if requests.get(url + "/health", timeout=.5).status_code == 200:
                            break
                    except requests.RequestException:
                        pass
                    if process.poll() is not None or time.monotonic() > deadline:
                        log.flush()
                        log.seek(0)
                        raise RuntimeError("Bank fixture failed: " + log.read())
                    time.sleep(.05)
                cls.banks["BANK" + letter] = {
                    "url": url, "api_key": "fixture-api-" + letter,
                    "signing_key": "fixture-signing-" + letter,
                    "prefixes": [pan[:6]],
                }
        except Exception:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls):
        for process, log in cls.processes:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=10)
            log.close()
        cls.temp.cleanup()

    def setUp(self):
        self.config = dict(TESTING=True, NETWORK_API_KEY="test-network-api",
                           NETWORK_SIGNING_KEY="test-network-signing", BANKS=self.banks,
                           NETWORK_JOURNAL=str(Path(self.temp.name) / f"{uuid.uuid4().hex}.sqlite3"))
        self.app = create_app(self.config)
        self.client = self.app.test_client()
        self.headers = {"X-Card-Network-Api-Key": "test-network-api"}

    def payload(self, issuer="A", acquirer="B", account=None, amount="10.00"):
        return dict(card_number=CARDS[issuer], transaction_ref="TXN-" + uuid.uuid4().hex,
                    idempotency_key="IDEM-" + uuid.uuid4().hex,
                    acquirer_bank_code="BANK" + acquirer,
                    acquirer_account_number=account or f"{acquirer}-TEST-ACCOUNT",
                    amount=amount, currency="SGD")

    def balance(self, letter):
        with closing(sqlite3.connect(self.paths[letter])) as conn:
            return conn.execute("SELECT balance FROM simulated_bank_accounts").fetchone()[0]

    def post(self, payload):
        response = self.client.post("/api/network/process-payment", json=payload, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        return response.get_json()

    def test_all_three_issuers_settle_once_on_replay(self):
        for issuer, acquirer in (("A", "B"), ("B", "C"), ("C", "A")):
            with self.subTest(issuer=issuer, acquirer=acquirer):
                before_issuer, before_acquirer = self.balance(issuer), self.balance(acquirer)
                payload = self.payload(issuer, acquirer)
                first = self.post(payload)
                self.assertEqual(first["payment_status"], "approved")
                self.assertEqual(first["settlement_status"], "settled")
                self.assertEqual(self.post(payload), first)
                self.assertEqual(self.balance(issuer), before_issuer - 10)
                self.assertEqual(self.balance(acquirer), before_acquirer + 10)
                status = self.client.get("/api/network/payments/" + payload["transaction_ref"], headers=self.headers)
                self.assertEqual(status.get_json(), first)

    def test_credit_decline_reverses_issuer_once(self):
        before = self.balance("A")
        payload = self.payload(account="B-MISSING-ACCOUNT")
        first = self.post(payload)
        self.assertEqual(first["authorisation_decision"], "approved")
        self.assertEqual(first["settlement_status"], "failed")
        self.assertEqual(self.balance("A"), before)
        self.assertEqual(self.post(payload), first)
        with closing(sqlite3.connect(self.paths["A"])) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM bank_reversals").fetchone()[0], 1)

    def test_declined_bank_result_is_stable_on_retry(self):
        bank = self.banks["BANKB"]
        headers = {"X-Bank-Code": "BANKB", "X-Bank-Api-Key": bank["api_key"]}
        ref = "SET-" + uuid.uuid4().hex.upper()
        body = dict(credit_op_key=ref + "-credit", settlement_ref=ref,
                    acquirer_account_number="B-TEST-ACCOUNT",
                    amount="10.00", currency="SGD")
        before = self.balance("B")
        with closing(sqlite3.connect(self.paths["B"])) as conn:
            conn.execute("UPDATE simulated_bank_accounts SET status='frozen'")
            conn.commit()
        try:
            first = requests.post(bank["url"] + "/accounts/credits", json=body,
                                  headers=headers, timeout=5).json()
            self.assertEqual(first["status"], "declined")
        finally:
            with closing(sqlite3.connect(self.paths["B"])) as conn:
                conn.execute("UPDATE simulated_bank_accounts SET status='active'")
                conn.commit()
        second = requests.post(bank["url"] + "/accounts/credits", json=body,
                               headers=headers, timeout=5).json()
        self.assertEqual(second, first)
        self.assertEqual(self.balance("B"), before)

    def test_lost_debit_response_is_recovered_from_bank_status(self):
        before = self.balance("A")
        payload = self.payload()
        original = requests.request
        lost = False

        def lose_after_commit(method, url, **kwargs):
            nonlocal lost
            response = original(method, url, **kwargs)
            if method == "POST" and url.endswith("/accounts/debits") and not lost:
                lost = True
                raise requests.Timeout()
            return response

        with patch("card_network.service.requests.request", side_effect=lose_after_commit):
            result = self.post(payload)
        self.assertTrue(lost)
        self.assertEqual(result["settlement_status"], "settled")
        self.assertEqual(self.balance("A"), before - 10)

    def test_credit_timeout_stays_pending_until_same_key_resumes(self):
        before_issuer, before_acquirer = self.balance("A"), self.balance("B")
        payload = self.payload()
        original = requests.request

        def unavailable_credit(method, url, **kwargs):
            if "/accounts/credits" in url:
                raise requests.Timeout()
            return original(method, url, **kwargs)

        with patch("card_network.service.requests.request", side_effect=unavailable_credit):
            pending = self.post(payload)
        self.assertEqual(pending["payment_status"], "pending")
        self.assertEqual(self.balance("A"), before_issuer - 10)
        self.assertEqual(self.balance("B"), before_acquirer)
        restarted = create_app(self.config).test_client()
        resumed = restarted.post(
            "/api/network/payments/" + payload["transaction_ref"] + "/resume",
            headers=self.headers)
        self.assertEqual(resumed.status_code, 200)
        self.assertEqual(resumed.get_json()["settlement_status"], "settled")
        self.assertEqual(self.balance("A"), before_issuer - 10)
        self.assertEqual(self.balance("B"), before_acquirer + 10)

    def test_crash_after_debit_commit_replays_without_second_debit(self):
        before = self.balance("A")
        payload = self.payload()
        service = self.app.extensions["card_network"]
        advance = service._advance
        crashed = False

        def fail_once(ref, phases, next_phase, **fields):
            nonlocal crashed
            if next_phase == "credit_pending" and not crashed:
                crashed = True
                raise RuntimeError("simulated process crash after bank debit")
            return advance(ref, phases, next_phase, **fields)

        with patch.object(service, "_advance", side_effect=fail_once):
            with self.assertRaisesRegex(RuntimeError, "simulated process crash"):
                self.client.post("/api/network/process-payment", json=payload, headers=self.headers)
        self.assertTrue(crashed)
        self.assertEqual(self.balance("A"), before - 10)
        recovered = self.post(payload)
        self.assertEqual(recovered["settlement_status"], "settled")
        self.assertEqual(self.balance("A"), before - 10)

    def test_same_operation_key_with_different_details_conflicts(self):
        payload = self.payload()
        settled = self.post(payload)
        ref = settled["settlement_ref"]
        issuer = self.banks["BANKA"]
        headers = {"X-Bank-Code": "BANKA", "X-Bank-Api-Key": issuer["api_key"]}
        body = dict(debit_op_key=ref + "-debit", settlement_ref=ref,
                    authorisation_id=settled["authorisation_id"],
                    amount="11.00", currency="SGD")
        response = requests.post(issuer["url"] + "/accounts/debits", json=body, headers=headers, timeout=5)
        self.assertEqual(response.status_code, 409)


if __name__ == "__main__":
    unittest.main()
