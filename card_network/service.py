"""Route authorisation messages over HTTP; never hold funds or persist PANs."""

import hashlib
import hmac
import json
import re
import sqlite3
from contextlib import closing
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlparse

import requests


REF = re.compile(r"^[A-Za-z0-9_-]{6,64}$")


class NetworkError(Exception):
    def __init__(self, code, message, status):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def signature(body, secret):
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hmac.new(secret.encode(), encoded.encode(), hashlib.sha256).hexdigest()


def amount_text(value):
    try:
        value = Decimal(str(value))
        if not value.is_finite() or not 0 < value <= Decimal("999999.99"):
            raise ValueError
        rounded = value.quantize(Decimal("0.01"))
        if value != rounded:
            raise ValueError
        return format(rounded, ".2f")
    except (InvalidOperation, ValueError, TypeError):
        raise NetworkError("invalid_amount", "Amount must be positive, at most 999999.99, with at most two decimal places.", 400)


class NetworkService:
    def __init__(self, config):
        self.secret = config["NETWORK_SIGNING_KEY"]
        self.banks = config["BANKS"]
        self.journal = config["NETWORK_JOURNAL"]
        if not config["NETWORK_API_KEY"] or not self.secret:
            raise RuntimeError("Configure CARD_NETWORK_API_KEY and CARD_NETWORK_SIGNING_KEY.")
        self.routes = {}
        for code, bank in self.banks.items():
            url = urlparse(bank["url"])
            if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password:
                raise RuntimeError(f"Invalid API URL for {code}.")
            if not bank["api_key"] or not bank["signing_key"]:
                raise RuntimeError(f"Configure API and signing keys for {code}.")
            for prefix in bank["prefixes"]:
                prefix = prefix.strip()
                if not re.fullmatch(r"[0-9]{6}|[0-9]{8}", prefix) or prefix in self.routes:
                    raise RuntimeError("Card prefixes must be unique six- or eight-digit values.")
                self.routes[prefix] = code
        Path(self.journal).parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.journal)) as conn, conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS routing_requests (
                transaction_ref TEXT PRIMARY KEY,
                idempotency_key TEXT NOT NULL UNIQUE,
                request_hash TEXT NOT NULL,
                bank_code TEXT NOT NULL,
                amount TEXT NOT NULL,
                currency TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )""")

    def _route(self, pan):
        for prefix in sorted(self.routes, key=len, reverse=True):
            if pan.startswith(prefix):
                return self.routes[prefix]
        raise NetworkError("unsupported_card", "No simulated bank is configured for this card prefix.", 422)

    def _remember(self, payload, code):
        # Keyed digest binds retries to the exact payment without storing PANs.
        digest = signature(payload, self.secret)
        values = (payload["transaction_ref"], payload["idempotency_key"], digest,
                  code, payload["amount"], payload["currency"])
        try:
            with closing(sqlite3.connect(self.journal, timeout=10)) as conn, conn:
                conn.execute("""INSERT OR IGNORE INTO routing_requests
                    (transaction_ref, idempotency_key, request_hash, bank_code, amount, currency)
                    VALUES (?, ?, ?, ?, ?, ?)""", values)
                saved = conn.execute("""SELECT transaction_ref, idempotency_key, request_hash,
                    bank_code, amount, currency FROM routing_requests
                    WHERE transaction_ref = ? OR idempotency_key = ?""", values[:2]).fetchall()
                if len(saved) != 1 or saved[0] != values:
                    raise NetworkError("idempotency_conflict", "This reference or idempotency key belongs to a different payment.", 409)
        except sqlite3.Error:
            raise NetworkError("journal_unavailable", "The card network could not record the request. Please retry later.", 503)

    def _bank_call(self, code, method, path, payload=None):
        bank = self.banks[code]
        try:
            response = requests.request(
                method, bank["url"].rstrip("/") + path,
                headers={"X-Bank-Code": code, "X-Bank-Api-Key": bank["api_key"]},
                json=payload, timeout=(3, 10), allow_redirects=False,
            )
        except requests.RequestException:
            raise NetworkError("bank_unavailable", "The bank result is unknown. Retry with the same references or check status.", 503)
        if response.status_code == 404 and method == "GET":
            raise NetworkError("authorisation_not_found", "The bank has no recorded authorisation yet. Retry the original request with the same references.", 404)
        if response.status_code != 200:
            raise NetworkError("bank_rejected_request", "The bank could not process the network request.", 502)
        try:
            body = response.json()
        except ValueError:
            raise NetworkError("invalid_bank_response", "The bank returned an unreadable response.", 502)
        if not isinstance(body, dict):
            raise NetworkError("invalid_bank_response", "The bank returned an invalid response.", 502)
        return body

    def _verified_result(self, code, body, ref, amount, currency):
        decision = body.get("decision")
        bank_signature = body.get("signature")
        auth_id = body.get("authorisation_id")
        if (decision not in ("approved", "declined")
                or body.get("transaction_ref") != ref
                or type(auth_id) is not int or auth_id <= 0
                or not isinstance(bank_signature, str)
                or (body.get("decline_reason") is not None and not isinstance(body["decline_reason"], str))):
            raise NetworkError("invalid_bank_response", "The bank response does not match this payment.", 502)
        expected = hmac.new(self.banks[code]["signing_key"].encode(),
                            f"{ref}|{amount}|{currency}|{decision}".encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected.encode(), bank_signature.encode()):
            raise NetworkError("invalid_bank_signature", "The bank response failed integrity verification.", 502)
        result = {
            "transaction_ref": ref, "bank_code": code, "amount": amount,
            "currency": currency, "decision": decision,
            "authorisation_id": auth_id, "decline_reason": body.get("decline_reason"),
            "message": "Payment approved." if decision == "approved" else "Payment declined.",
        }
        result["signature"] = signature(result, self.secret)
        return result

    def authorise(self, payload):
        if not isinstance(payload, dict):
            raise NetworkError("invalid_request", "A JSON object is required.", 400)
        pan = payload.get("card_number")
        if not isinstance(pan, str) or not re.fullmatch(r"[0-9]{13,19}", pan):
            raise NetworkError("invalid_card", "A demo card number is required.", 400)
        for field in ["transaction_ref", "idempotency_key"]:
            if not isinstance(payload.get(field), str) or not REF.fullmatch(payload[field]):
                raise NetworkError("invalid_request", f"A valid {field} is required.", 400)
        currency = payload.get("currency", "SGD")
        if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
            raise NetworkError("invalid_currency", "Currency must be three uppercase letters.", 400)
        payment = {"card_number": pan, "transaction_ref": payload["transaction_ref"],
                   "idempotency_key": payload["idempotency_key"],
                   "amount": amount_text(payload.get("amount")), "currency": currency}
        code = self._route(pan)
        self._remember(payment, code)
        bank_payload = {key: value for key, value in payment.items() if key != "card_number"}
        bank_payload["account_number"] = pan  # Existing bank API accepts PANs under this field.
        body = self._bank_call(code, "POST", "/authorise", bank_payload)
        return self._verified_result(code, body, payment["transaction_ref"], payment["amount"], currency)

    def verify_account(self, payload):
        """Route a settlement-account check to the bank selected by its code."""
        if not isinstance(payload, dict):
            raise NetworkError("invalid_request", "A JSON object is required.", 400)
        code = payload.get("bank_code")
        account_number = payload.get("account_number")
        holder_name = payload.get("account_holder_name")
        if not isinstance(code, str) or code not in self.banks:
            raise NetworkError("unsupported_bank", "Select a supported simulated bank.", 400)
        if not isinstance(account_number, str) or not re.fullmatch(
            r"[A-Za-z0-9-]{4,34}", account_number.strip()
        ):
            raise NetworkError("invalid_account", "A valid account number is required.", 400)
        if not isinstance(holder_name, str) or not 2 <= len(" ".join(holder_name.split())) <= 150:
            raise NetworkError("invalid_account", "A valid account holder name is required.", 400)

        bank_payload = {
            "account_number": account_number.strip().upper(),
            "account_holder_name": " ".join(holder_name.split()),
        }
        body = self._bank_call(code, "POST", "/accounts/verify", bank_payload)
        if type(body.get("verified")) is not bool:
            raise NetworkError("invalid_bank_response", "The bank returned an invalid verification result.", 502)
        if body.get("account_status") is not None and not isinstance(body["account_status"], str):
            raise NetworkError("invalid_bank_response", "The bank returned an invalid verification result.", 502)
        if body.get("currency") is not None and not re.fullmatch(r"[A-Z]{3}", str(body["currency"])):
            raise NetworkError("invalid_bank_response", "The bank returned an invalid verification result.", 502)

        result = {
            "bank_code": code,
            "verified": body["verified"],
            "account_status": body.get("account_status"),
            "currency": body.get("currency"),
            "message": "Account verified." if body["verified"] else "The account details could not be verified.",
        }
        result["signature"] = signature(result, self.secret)
        return result

    def lookup(self, ref):
        if not REF.fullmatch(ref):
            raise NetworkError("invalid_reference", "A valid transaction reference is required.", 400)
        try:
            with closing(sqlite3.connect(self.journal, timeout=10)) as conn:
                saved = conn.execute("SELECT bank_code, amount, currency FROM routing_requests WHERE transaction_ref = ?", (ref,)).fetchone()
        except sqlite3.Error:
            raise NetworkError("journal_unavailable", "The card network could not read the request.", 503)
        if saved is None:
            raise NetworkError("authorisation_not_found", "The card network has no record of this transaction.", 404)
        code, amount, currency = saved
        body = self._bank_call(code, "GET", f"/authorisation/{ref}")
        if body.get("amount") != amount or body.get("currency") != currency:
            raise NetworkError("invalid_bank_response", "The bank status does not match the original payment.", 502)
        return self._verified_result(code, body, ref, amount, currency)
