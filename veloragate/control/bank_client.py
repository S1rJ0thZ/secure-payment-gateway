"""VeloraGate card-network client; bank credentials live in card_network.

The module and CardNetworkResponse names are retained for existing checkout callers.
"""

import hashlib
import hmac
import json
import os
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlparse

import requests


def tls_verify_for(url: str) -> bool | str:
    """Select the local FYP CA or the system trust store for HTTPS."""
    parsed = urlparse(url)
    if parsed.scheme.lower() != "https":
        return True

    default_ca = (
        Path(__file__).resolve().parents[2]
        / "certificates"
        / "local"
        / "ca"
        / "fyp-root-ca.crt"
    )
    configured_ca = os.getenv("TLS_CA_CERT_FILE")
    if configured_ca:
        ca_file = Path(configured_ca)
    elif parsed.hostname and parsed.hostname.endswith(".test"):
        ca_file = default_ca
    else:
        return True

    if not ca_file.is_file():
        raise RuntimeError(f"The TLS Root CA certificate was not found: {ca_file}")
    return str(ca_file)


# Custom CardNetworkResponse datatype
@dataclass(frozen=True)
class CardNetworkResponse:
    success: bool
    message: str
    decision: str | None = None
    decline_reason: str | None = None
    authorisation_id: int | None = None
    signature_valid: bool = False
    bank_code: str | None = None
    payment_status: str | None = None
    settlement_status: str | None = None
    settlement_ref: str | None = None
    settlement_failure_code: str | None = None


# Private methods

# Calls the card network's API
#   func(, *,)  --> ALL arguments after are keywork arguments
def _call(method, path, *, transaction_ref, payload=None):
    # Retreive API credentials from environment variable
    api_key = os.getenv("CARD_NETWORK_API_KEY", "")
    signing_key = os.getenv("CARD_NETWORK_SIGNING_KEY", "")

    # Check if credentials exist
    if not api_key or not signing_key:
        return CardNetworkResponse(False, "Card network credentials are not configured.")

    # Get the Card Network's URL
    url = os.getenv(
        "CARD_NETWORK_API_URL", "https://card-network.test:5004/api/network"
    ).rstrip("/")


    # Send HTTP request to card network
    try:
        response = requests.request(
            method, url + path,
            headers={"X-Card-Network-Api-Key": api_key},
            json=payload, timeout=(3, 20), allow_redirects=False,
            verify=tls_verify_for(url),
        )

    except (requests.RequestException, RuntimeError):
        return CardNetworkResponse(False, "The card network result is unknown. Check status before retrying.")

    # Check HTTP status code if not ok
    if response.status_code != 200:
        return CardNetworkResponse(False, "The card network could not confirm the authorisation.")


    # Convert json body to dictionary (Handle errors if unable to do so)
    try:
        body = response.json()
    except ValueError:
        return CardNetworkResponse(False, "The card network returned an unreadable response.")

    # Sanity check that the data type is a dictionary
    if not isinstance(body, dict):
        return CardNetworkResponse(False, "The card network returned an invalid response.")


    # Verify the payload's signature (Ensure integrity)
    supplied = body.pop("signature", None)
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    expected = hmac.new(signing_key.encode(), encoded.encode(), hashlib.sha256).hexdigest()
    # Compare the HMAC
    if not isinstance(supplied, str) or not hmac.compare_digest(expected.encode(), supplied.encode()):
        return CardNetworkResponse(False, "The card network response failed integrity verification.")

    # Validate the response body's values
    if (body.get("transaction_ref") != transaction_ref
            or body.get("authorisation_decision") not in ("approved", "declined", "unknown")
            or body.get("bank_code") not in ("BANKA", "BANKB", "BANKC")
            or (body.get("authorisation_decision") != "unknown" and
                (type(body.get("authorisation_id")) is not int or body["authorisation_id"] <= 0))
            or body.get("payment_status") not in ("approved", "declined", "pending")
            or body.get("settlement_status") not in ("not_started", "pending", "settled", "failed")
            or (body.get("settlement_ref") is not None and not isinstance(body["settlement_ref"], str))
            or (body.get("decline_reason") is not None and not isinstance(body["decline_reason"], str))):
        return CardNetworkResponse(False, "The card network response does not match this payment.")

    if payload is not None and (body.get("amount") != payload["amount"] or body.get("currency") != payload["currency"]):
        return CardNetworkResponse(False, "The card network response does not match the payment amount or currency.")

    return CardNetworkResponse(
        True, body.get("message", "Payment status received."),
        decision=body["authorisation_decision"], decline_reason=body.get("decline_reason"),
        authorisation_id=body["authorisation_id"], signature_valid=True, bank_code=body["bank_code"],
        payment_status=body["payment_status"], settlement_status=body["settlement_status"],
        settlement_ref=body.get("settlement_ref"),
        settlement_failure_code=body.get("settlement_failure_code"),
    )




# Public methods

# Validate payload and send to card network
def request_payment(*, card_number: str, transaction_ref: str, idempotency_key: str,
                            acquirer_bank_code: str, acquirer_account_number: str, amount: Decimal, currency: str = "SGD") -> CardNetworkResponse:
    """Send the saved card PAN to the network, which chooses the issuing bank."""
    try:
        # Intializes a decimal object
        value = Decimal(str(amount))

        # Validate transaction amount
        #   Check if that amount:
        #       * Is finite
        #       * Positive
        #       * Less than 1,000,000.00
        if not value.is_finite() or value <= 0 or value > Decimal("999999.99"):
            raise ValueError

        # Round transaction amount to 2 decimal place and check if it stays the same        if not the same --> transaction amount is invalid
        rounded = value.quantize(Decimal("0.01"))
        if value != rounded:
            raise ValueError

    except (ValueError, InvalidOperation):
        return CardNetworkResponse(False, "A valid payment amount is required.")

    return _call("POST", "/process-payment", transaction_ref=transaction_ref, payload={
        "card_number": card_number, "transaction_ref": transaction_ref,
        # Merchant idempotency keys are not globally unique; transaction refs are.
        # New idempotency key = sha-256 (<transaction_ref>:<idempotency_key>)
        "idempotency_key": hashlib.sha256(f"{transaction_ref}:{idempotency_key}".encode()).hexdigest(),
        "acquirer_bank_code": acquirer_bank_code, "acquirer_account_number": acquirer_account_number,
        "amount": format(rounded, ".2f"), "currency": currency,
    })


# Get authorisation reference from the card network
def check_authorisation(transaction_ref: str) -> CardNetworkResponse:
    """Resolve a lost response through the network's durable routing journal."""
    if not isinstance(transaction_ref, str) or not re.fullmatch(r"[A-Za-z0-9_-]{6,64}", transaction_ref):
        return CardNetworkResponse(False, "A valid transaction reference is required.")

    return _call("GET", f"/payments/{transaction_ref}", transaction_ref=transaction_ref)


def resume_payment(transaction_ref: str) -> CardNetworkResponse:
    """Ask the network to continue a recorded payment without repeating authorisation."""
    if not isinstance(transaction_ref, str) or not re.fullmatch(r"[A-Za-z0-9_-]{6,64}", transaction_ref):
        return CardNetworkResponse(False, "A valid transaction reference is required.")
    return _call("POST", f"/payments/{transaction_ref}/resume", transaction_ref=transaction_ref)
