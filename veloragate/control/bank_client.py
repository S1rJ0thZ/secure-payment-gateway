"""VeloraGate card-network client; bank credentials live in card_network.

The module and BankResponse names are retained for existing checkout callers.
"""

import hashlib
import hmac
import json
import os
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

import requests


@dataclass(frozen=True)
class BankResponse:
    success: bool
    message: str
    decision: str | None = None
    decline_reason: str | None = None
    authorisation_id: int | None = None
    signature_valid: bool = False
    bank_code: str | None = None


def _call(method, path, *, transaction_ref, payload=None):
    api_key = os.getenv("CARD_NETWORK_API_KEY", "")
    signing_key = os.getenv("CARD_NETWORK_SIGNING_KEY", "")
    if not api_key or not signing_key:
        return BankResponse(False, "Card network credentials are not configured.")
    url = os.getenv("CARD_NETWORK_API_URL", "http://127.0.0.1:5004/api/network").rstrip("/")
    try:
        response = requests.request(
            method, url + path,
            headers={"X-Card-Network-Api-Key": api_key},
            json=payload, timeout=(3, 20), allow_redirects=False,
        )
    except requests.RequestException:
        return BankResponse(False, "The card network result is unknown. Check status before retrying.")
    if response.status_code != 200:
        return BankResponse(False, "The card network could not confirm the authorisation.")
    try:
        body = response.json()
    except ValueError:
        return BankResponse(False, "The card network returned an unreadable response.")
    if not isinstance(body, dict):
        return BankResponse(False, "The card network returned an invalid response.")
    supplied = body.pop("signature", None)
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    expected = hmac.new(signing_key.encode(), encoded.encode(), hashlib.sha256).hexdigest()
    if not isinstance(supplied, str) or not hmac.compare_digest(expected.encode(), supplied.encode()):
        return BankResponse(False, "The card network response failed integrity verification.")
    if (body.get("transaction_ref") != transaction_ref
            or body.get("decision") not in ("approved", "declined")
            or body.get("bank_code") not in ("BANKA", "BANKB", "BANKC")
            or type(body.get("authorisation_id")) is not int
            or body["authorisation_id"] <= 0
            or (body.get("decline_reason") is not None and not isinstance(body["decline_reason"], str))):
        return BankResponse(False, "The card network response does not match this payment.")
    if payload is not None and (body.get("amount") != payload["amount"] or body.get("currency") != payload["currency"]):
        return BankResponse(False, "The card network response does not match the payment amount or currency.")
    return BankResponse(
        True, "Payment approved." if body["decision"] == "approved" else "Payment declined.",
        decision=body["decision"], decline_reason=body.get("decline_reason"),
        authorisation_id=body["authorisation_id"], signature_valid=True, bank_code=body["bank_code"],
    )


def request_authorisation(*, account_number: str, transaction_ref: str,
                          idempotency_key: str, amount: Decimal, currency: str = "SGD") -> BankResponse:
    """Send the saved card PAN to the network, which chooses the issuing bank."""
    try:
        value = Decimal(str(amount))
        if not value.is_finite() or value <= 0 or value > Decimal("999999.99"):
            raise ValueError
        rounded = value.quantize(Decimal("0.01"))
        if value != rounded:
            raise ValueError
    except (ValueError, InvalidOperation):
        return BankResponse(False, "A valid payment amount is required.")
    return _call("POST", "/authorise", transaction_ref=transaction_ref, payload={
        "card_number": account_number, "transaction_ref": transaction_ref,
        # Merchant idempotency keys are not globally unique; transaction refs are.
        "idempotency_key": hashlib.sha256(f"{transaction_ref}:{idempotency_key}".encode()).hexdigest(),
        "amount": format(rounded, ".2f"), "currency": currency,
    })


def check_authorisation(transaction_ref: str) -> BankResponse:
    """Resolve a lost response through the network's durable routing journal."""
    if not isinstance(transaction_ref, str) or not re.fullmatch(r"[A-Za-z0-9_-]{6,64}", transaction_ref):
        return BankResponse(False, "A valid transaction reference is required.")
    return _call("GET", f"/authorisation/{transaction_ref}", transaction_ref=transaction_ref)
