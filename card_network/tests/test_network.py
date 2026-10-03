"""Run: python -m unittest discover -s card_network/tests -v.

Uses real bank HTTP services with disposable SQLite databases; never uses Aiven.
"""

import importlib.util
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import requests
from werkzeug.serving import make_server

from card_network.app import create_app
from card_network.service import signature


ROOT = Path(__file__).resolve().parents[2]
CARDS = {"A": "4242424242424242", "B": "5555555555554444", "C": "4000000000000002"}
spec = importlib.util.spec_from_file_location("gateway_network_client", ROOT / "veloragate/control/bank_client.py")
gateway = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = gateway
spec.loader.exec_module(gateway)


class NetworkIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(cls.temp.cleanup)
        cls.banks = {}
        cls.db_paths = {}
        for letter in CARDS:
            with closing(socket.socket()) as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            path = Path(cls.temp.name) / f"bank-{letter}.sqlite3"
            cls.db_paths[letter] = path
            log = open(Path(cls.temp.name) / f"bank-{letter}.log", "w+")
            cls.addClassCleanup(log.close)
            process = subprocess.Popen([sys.executable, str(Path(__file__).with_name("bank_fixture.py")), letter, str(port), str(path)],
                                       cwd=ROOT, stdout=log, stderr=log)
            cls.addClassCleanup(cls.stop_process, process)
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
            cls.banks["BANK" + letter] = {"url": url, "api_key": "fixture-api-" + letter,
                "signing_key": "fixture-signing-" + letter, "prefixes": [CARDS[letter][:6]]}

    @staticmethod
    def stop_process(process):
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=10)

    def setUp(self):
        self.config = {"TESTING": True, "NETWORK_API_KEY": "test-network-api",
            "NETWORK_SIGNING_KEY": "test-network-signing", "BANKS": self.banks,
            "NETWORK_JOURNAL": str(Path(self.temp.name) / (uuid.uuid4().hex + ".sqlite3"))}
        self.app = create_app(self.config)
        self.client = self.app.test_client()
        self.headers = {"X-Card-Network-Api-Key": "test-network-api"}
        self.server = make_server("127.0.0.1", 0, self.app)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_server)
        env = patch.dict(os.environ, {"CARD_NETWORK_API_KEY": "test-network-api",
            "CARD_NETWORK_SIGNING_KEY": "test-network-signing",
            "CARD_NETWORK_API_URL": f"http://127.0.0.1:{self.server.server_port}/api/network"})
        env.start()
        self.addCleanup(env.stop)

    def stop_server(self):
        self.server.shutdown()
        self.thread.join(timeout=5)
        self.server.server_close()

    def payload(self, letter="A", **overrides):
        ref = "TXN-" + uuid.uuid4().hex
        return {"card_number": CARDS[letter], "transaction_ref": ref,
                "idempotency_key": "IDEM-" + uuid.uuid4().hex,
                "acquirer_bank_code": "BANK" + letter,
                "acquirer_account_number": letter + "-TEST-ACCOUNT",
                "amount": "100.00", "currency": "SGD", **overrides}

    def gateway_request(self, payload):
        return gateway.request_payment(card_number=payload["card_number"],
            transaction_ref=payload["transaction_ref"], idempotency_key=payload["idempotency_key"],
            acquirer_bank_code=payload["acquirer_bank_code"],
            acquirer_account_number=payload["acquirer_account_number"],
            amount=Decimal(payload["amount"]), currency=payload["currency"])

    def test_gateway_to_all_three_banks_and_status_after_network_restart(self):
        for letter in CARDS:
            with self.subTest(bank=letter):
                payload = self.payload(letter, amount="10")
                approved = self.gateway_request(payload)
                self.assertTrue(approved.success, approved.message)
                self.assertEqual(approved.decision, "approved")
                self.assertEqual(approved.bank_code, "BANK" + letter)
                self.assertTrue(approved.signature_valid)
                replay = self.gateway_request(payload)
                self.assertEqual(replay.authorisation_id, approved.authorisation_id)
                status = gateway.check_authorisation(payload["transaction_ref"])
                self.assertTrue(status.success, status.message)
                # Fresh app instance uses the persisted route, without needing PAN.
                restarted = create_app(self.config).test_client()
                response = restarted.get("/api/network/authorisation/" + payload["transaction_ref"], headers=self.headers)
                self.assertEqual(response.status_code, 200)
                with closing(sqlite3.connect(self.db_paths[letter])) as conn:
                    self.assertEqual(conn.execute("SELECT balance FROM simulated_bank_accounts").fetchone()[0], 500)
                    self.assertEqual(conn.execute("SELECT COUNT(*) FROM bank_authorisations WHERE transaction_ref=?", (payload["transaction_ref"],)).fetchone()[0], 1)
        content = Path(self.config["NETWORK_JOURNAL"]).read_bytes()
        for pan in CARDS.values():
            self.assertNotIn(pan.encode(), content)

    def test_declines_and_unknown_cards_are_not_mock_approved(self):
        for letter in CARDS:
            result = self.gateway_request(self.payload(letter, amount="900.00"))
            self.assertTrue(result.success)
            self.assertEqual(result.decline_reason, "insufficient_funds")
            mismatch = self.gateway_request(self.payload(letter, currency="USD"))
            self.assertEqual(mismatch.decline_reason, "currency_mismatch")
        missing = self.gateway_request(self.payload(card_number="4242420000000000"))
        self.assertEqual(missing.decline_reason, "account_not_found")
        unsupported = self.gateway_request(self.payload(card_number="6011111111111117"))
        self.assertFalse(unsupported.success)

    def test_authentication_and_validation(self):
        self.assertEqual(self.client.post("/api/network/process-payment", json=self.payload()).status_code, 401)
        self.assertEqual(self.client.get("/api/network/authorisation/TXN-unknown").status_code, 401)
        for updates in [{"amount": "Infinity"}, {"amount": "NaN"}, {"amount": "1.001"}, {"transaction_ref": 123}, {"card_number": None}]:
            self.assertEqual(self.client.post("/api/network/process-payment", json=self.payload(**updates), headers=self.headers).status_code, 400)

    def test_settlement_account_verification_routes_to_each_bank(self):
        self.assertEqual(
            self.client.post("/api/network/accounts/verify", json={}).status_code, 401
        )
        for letter in CARDS:
            with self.subTest(bank=letter):
                response = self.client.post(
                    "/api/network/accounts/verify",
                    json={
                        "bank_code": "BANK" + letter,
                        "account_number": letter + "-TEST-ACCOUNT",
                        "account_holder_name": "Test customer",
                    },
                    headers=self.headers,
                )
                self.assertEqual(response.status_code, 200)
                body = response.get_json()
                supplied = body.pop("signature")
                self.assertTrue(body["verified"])
                self.assertEqual(body["currency"], "SGD")
                self.assertEqual(supplied, signature(body, "test-network-signing"))

                mismatch = self.client.post(
                    "/api/network/accounts/verify",
                    json={
                        "bank_code": "BANK" + letter,
                        "account_number": letter + "-TEST-ACCOUNT",
                        "account_holder_name": "Wrong name",
                    },
                    headers=self.headers,
                )
                self.assertEqual(mismatch.status_code, 200)
                self.assertFalse(mismatch.get_json()["verified"])

    def test_conflicting_retry_is_rejected_before_contacting_bank(self):
        payload = self.payload()
        self.assertEqual(self.client.post("/api/network/process-payment", json=payload, headers=self.headers).status_code, 200)
        for updates in [{"amount": "200.00"}, {"card_number": CARDS["B"]}, {"transaction_ref": "TXN-CHANGED"}, {"idempotency_key": "IDEM-CHANGED"}]:
            with patch.object(self.app.extensions["card_network"], "_bank_call") as bank:
                response = self.client.post("/api/network/process-payment", json={**payload, **updates}, headers=self.headers)
                self.assertEqual(response.status_code, 409)
                bank.assert_not_called()

    def test_bank_timeout_can_be_retried_without_duplicate_authorisation(self):
        payload = self.payload()
        with patch("card_network.service.requests.request", side_effect=requests.Timeout):
            response = self.client.post("/api/network/process-payment", json=payload, headers=self.headers)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.get_json()["payment_status"], "pending")
        status = self.client.get("/api/network/authorisation/" + payload["transaction_ref"], headers=self.headers)
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.get_json()["payment_status"], "pending")
        for _ in range(2):
            self.assertEqual(self.client.post("/api/network/process-payment", json=payload, headers=self.headers).status_code, 200)
        with closing(sqlite3.connect(self.db_paths["A"])) as conn:
            count = conn.execute("SELECT COUNT(*) FROM bank_authorisations WHERE transaction_ref=?", (payload["transaction_ref"],)).fetchone()[0]
            self.assertEqual(count, 1)

    def test_invalid_bank_signature_is_rejected(self):
        payload = self.payload()
        body = {"decision": "approved", "transaction_ref": payload["transaction_ref"], "authorisation_id": 1, "signature": "invalid"}
        with patch.object(self.app.extensions["card_network"], "_bank_call", return_value=body):
            response = self.client.post("/api/network/process-payment", json=payload, headers=self.headers)
            self.assertEqual(response.status_code, 502)

    def test_gateway_rejects_tampered_response_and_timeout(self):
        payload = self.payload()
        body = {"transaction_ref": payload["transaction_ref"], "authorisation_decision": "approved",
                "bank_code": "BANKA", "authorisation_id": 1, "amount": "100.00",
                "currency": "SGD", "decline_reason": None, "payment_status": "approved",
                "settlement_ref": "SET-TEST", "settlement_status": "settled",
                "settlement_failure_code": None, "message": "Payment settled."}
        body["signature"] = signature(body, "test-network-signing")
        body["authorisation_id"] = 999
        with patch.object(gateway.requests, "request") as call:
            call.return_value.status_code = 200
            call.return_value.json.return_value = body
            self.assertFalse(self.gateway_request(payload).success)
        with patch.object(gateway.requests, "request", side_effect=requests.Timeout):
            self.assertFalse(self.gateway_request(payload).success)

    def test_gateway_does_not_send_bank_credentials(self):
        with patch.object(gateway.requests, "request") as call:
            call.return_value.status_code = 503
            self.gateway_request(self.payload())
            headers = call.call_args.kwargs["headers"]
            self.assertEqual(set(headers), {"X-Card-Network-Api-Key"})

    def test_saved_card_checkout_uses_real_network_and_bank(self):
        env = {**os.environ, "DATABASE_URL": "sqlite:///:memory:",
               "SECRET_KEY": "checkout-fixture-secret", "TEST_REAL_CARD_NETWORK": "1"}
        result = subprocess.run([sys.executable, str(ROOT / "veloragate/test/test_saved_vault_payment.py")],
                                cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        with closing(sqlite3.connect(self.db_paths["A"])) as conn:
            self.assertEqual(conn.execute("SELECT balance FROM simulated_bank_accounts").fetchone()[0], 500)

    def test_invalid_bank_credentials_do_not_approve(self):
        with patch.dict(self.banks["BANKA"], {"api_key": "wrong-api-key"}):
            response = self.client.post("/api/network/process-payment", json=self.payload(), headers=self.headers)
            self.assertEqual(response.status_code, 502)


if __name__ == "__main__":
    unittest.main()
