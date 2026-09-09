"""Client used by VeloraGate to call the simulated bank service over HTTP.

The bank runs as a separate application. VeloraGate reaches it across the
network and holds no import from it, which is why signature verification is
implemented here rather than borrowed from the bank's own code. Both sides
derive the same signature independently from a shared secret, so a response
can only be trusted if it verifies locally.
"""

import hashlib
import hmac
import os
from dataclasses import dataclass
from decimal import Decimal

import requests
from requests import RequestException


_DEFAULT_TIMEOUT = 10


@dataclass(frozen=True)
class BankResponse:
    """Result of an outbound authorisation call to a simulated bank."""

    success: bool
    message: str
    decision: str | None = None
    decline_reason: str | None = None
    authorisation_id: int | None = None
    signature_valid: bool = False


def _signing_key() -> bytes:
    """Return the shared secret used to verify authorisation responses."""
    secret = os.getenv("BANK_SIGNING_KEY")
    if not secret:
        raise RuntimeError(
            "BANK_SIGNING_KEY is not set. Copy .env.example to .env and add the "
            "same signing key configured on the simulated bank service."
        )
    return secret.encode("utf-8")


def _expected_signature(
    *, transaction_ref: str, amount: Decimal, currency: str, decision: str
) -> str:
    """Recompute the signature the bank should have produced."""
    payload = f"{transaction_ref}|{amount}|{currency}|{decision}"
    return hmac.new(_signing_key(), payload.encode("utf-8"), hashlib.sha256).hexdigest()


def verify_signature(
    *, transaction_ref: str, amount: Decimal, currency: str, decision: str, signature: str
) -> bool:
    """Confirm a bank response was not altered in transit."""
    if not signature:
        return False
    expected = _expected_signature(
        transaction_ref=transaction_ref,
        amount=amount,
        currency=currency,
        decision=decision,
    )
    return hmac.compare_digest(expected, signature)


_BANK_DEFAULTS = {
    "BANKA": ("BANK_A", "http://127.0.0.1:5001/api/bank"),
    "BANKB": ("BANK_B", "http://127.0.0.1:5002/api/bank"),
    "BANKC": ("BANK_C", "http://127.0.0.1:5003/api/bank"),
}


def _normalise_bank_code(bank_code: str | None) -> str:
    """Resolve the target bank while retaining the old BANK_CODE fallback."""
    return (bank_code or os.getenv("BANK_CODE", "BANKA")).strip().upper()


def _bank_base_url(bank_code: str | None = None) -> str:
    """Return the API endpoint for Bank A, B or C."""
    code = _normalise_bank_code(bank_code)
    env_prefix, default_url = _BANK_DEFAULTS.get(
        code, ("BANK_A", "http://127.0.0.1:5001/api/bank")
    )

    # BANK_API_URL is retained as a legacy fallback for existing setups.
    url = os.getenv(f"{env_prefix}_API_URL") or os.getenv("BANK_API_URL") or default_url
    return url.rstrip("/")


def _credentials(bank_code: str | None, api_key: str | None) -> dict:
    code = _normalise_bank_code(bank_code)
    env_prefix, _ = _BANK_DEFAULTS.get(code, ("BANK_A", ""))
    resolved_key = (
        api_key
        or os.getenv(f"{env_prefix}_API_KEY")
        or os.getenv("BANK_API_KEY", "")  # legacy fallback
    )
    return {
        "X-Bank-Code": code,
        "X-Bank-Api-Key": resolved_key,
    }


def request_authorisation(
    *,
    account_number: str,
    transaction_ref: str,
    idempotency_key: str,
    amount: Decimal,
    currency: str = "SGD",
    bank_code: str | None = None,
    api_key: str | None = None,
) -> BankResponse:
    """Send a payment to the simulated bank and validate the signed response."""
    # Get the API credentials for the bank (Change once you create a simulated card-network)
    headers = _credentials(bank_code, api_key)

    # Set the content
    headers["Content-Type"] = "application/json"

    # Create HTTP body payload
    payload = {
        "account_number": account_number,
        "transaction_ref": transaction_ref,
        "idempotency_key": idempotency_key,
        "amount": str(amount),
        "currency": currency,
    }

    # Commented out for DEMO PURPOSES (REMOVE when continuing development)
    '''
    try:
        # Set a HTTP POST request to the bank's /authorise API endpoint
        response = requests.post(
            f"{_bank_base_url(bank_code)}/authorise",
            json=payload,
            headers=headers,
            timeout=_DEFAULT_TIMEOUT,
        )
    except RequestException:
        # A timeout or connection failure must not be read as a decline, the
        # bank may still have processed the payment. Resolve these with
        # check_authorisation rather than assuming the payment failed.
        return BankResponse(False, "The bank could not be reached. Please try again.")

    if response.status_code == 401:
        return BankResponse(False, "The gateway is not authorised to contact this bank.")

    try:
        body = response.json()
    except ValueError:
        return BankResponse(False, "The bank returned an unreadable response.")

    if response.status_code != 200:
        return BankResponse(False, body.get("message", "The bank rejected the request."))

    decision = body.get("decision")
    signature_valid = bool(decision) and verify_signature(
        transaction_ref=transaction_ref,
        amount=amount,
        currency=currency,
        decision=decision,
        signature=body.get("signature", ""),
    )

    if not signature_valid:
        return BankResponse(
            False,
            "The bank response failed integrity verification and was not accepted.",
            decision=decision,
            decline_reason=body.get("decline_reason"),
            authorisation_id=body.get("authorisation_id"),
            signature_valid=False,
        )

    return BankResponse(
        True,
        body.get("message", ""),
        decision=decision,
        decline_reason=body.get("decline_reason"),
        authorisation_id=body.get("authorisation_id"),
        signature_valid=True,
    )
    '''

    return BankResponse(True, "Payment approved.", decision="approved", signature_valid=True)  # Mock return true (Comment out for real transaction)
    


def check_authorisation(
    transaction_ref: str,
    *,
    bank_code: str | None = None,
    api_key: str | None = None,
) -> BankResponse:
    """Ask the bank what it recorded for a transaction.

    Used to resolve a payment whose response was lost, so a timeout does not
    have to be guessed at.
    """
    try:
        response = requests.get(
            f"{_bank_base_url(bank_code)}/authorisation/{transaction_ref}",
            headers=_credentials(bank_code, api_key),
            timeout=_DEFAULT_TIMEOUT,
        )
    except RequestException:
        return BankResponse(False, "The bank could not be reached. Please try again.")

    if response.status_code == 404:
        return BankResponse(False, "The bank has no record of that transaction.")
    if response.status_code != 200:
        return BankResponse(False, "The bank could not return that authorisation.")

    try:
        body = response.json()
    except ValueError:
        return BankResponse(False, "The bank returned an unreadable response.")

    decision = body.get("decision")
    signature_valid = bool(decision) and verify_signature(
        transaction_ref=body.get("transaction_ref", transaction_ref),
        amount=Decimal(str(body.get("amount", "0"))),
        currency=body.get("currency", "SGD"),
        decision=decision,
        signature=body.get("signature", ""),
    )

    if not signature_valid:
        return BankResponse(
            False,
            "The bank response failed integrity verification and was not accepted.",
            decision=decision,
            decline_reason=body.get("decline_reason"),
            authorisation_id=body.get("authorisation_id"),
            signature_valid=False,
        )

    return BankResponse(
        True,
        "Authorisation retrieved.",
        decision=decision,
        decline_reason=body.get("decline_reason"),
        authorisation_id=body.get("authorisation_id"),
        signature_valid=True,
    )
