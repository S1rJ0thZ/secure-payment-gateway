"""HTTP boundary for the simulated bank authorisation API.

These routes are machine facing rather than browser facing, so they accept and
return JSON and authenticate with a bank code and API key instead of a session
cookie.
"""

from flask import Blueprint, jsonify, request

from control.bank_control import (
    authenticate_client,
    Authorisation,
    AuthorisationResult,
    verify_account,
)


bank_blueprint = Blueprint("bank", __name__, url_prefix="/api/bank")


# API Creedential VALIATION
def _unauthorised():
    return jsonify({"error": "invalid_credentials", "message": "Bank credentials are not valid."}), 401


# Check the API creds + Return our bank's details
def _authenticated_client():
    """Resolve the calling bank from request headers."""
    return authenticate_client(
        request.headers.get("X-Bank-Code", ""),
        request.headers.get("X-Bank-Api-Key", ""),
    )




# API ROUTES
@bank_blueprint.post("/authorise")
def authorise():
    """Authorise a payment against a simulated bank account."""
    # Authenticate the client's API credentials and get our bank's details
    bank = _authenticated_client()
    if bank is None:
        return _unauthorised()

    # Check payload type is python dictionary
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return (
            jsonify({"error": "invalid_payload", "message": "A JSON request body is required."}),
            400,
        )

    # Authorise payment + Check result
    result: AuthorisationResult = Authorisation.authorise_payment(
        bank=bank,
        card_number=payload.get("card_number", ""),
        transaction_ref=payload.get("transaction_ref", ""),
        idempotency_key=payload.get("idempotency_key", ""),
        raw_amount=payload.get("amount"),
        currency=payload.get("currency", "SGD"),
    )

    if not result.success:
        return jsonify({"error": "invalid_request", "message": result.message}), 400

    # Return decision result
    return jsonify(
        {
            "decision": result.decision,
            "decline_reason": result.decline_reason,
            "authorisation_id": result.authorisation_id,
            "transaction_ref": payload.get("transaction_ref", "").strip(),
            "signature": result.signature,
            "message": result.message,
        }
    )


# api/bank/accounts
# Verify account
@bank_blueprint.post("/accounts/verify")
def account_verification():
    """Verify merchant settlement-account details for a trusted network caller."""
    if _authenticated_client() is None:
        return _unauthorised()

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "invalid_payload", "message": "A JSON request body is required."}), 400

    result = verify_account(
        payload.get("account_number", ""), payload.get("account_holder_name", "")
    )

    if not result.success:
        return jsonify({"error": "invalid_request", "message": result.message}), 400
    return jsonify(
        {
            "verified": result.verified,
            "account_status": result.account_status,
            "currency": result.currency,
            "message": result.message,
        }
    )




# Verify authorisation status (Called when authorisation result fails to reach client)
@bank_blueprint.get("/authorisation/<transaction_ref>")
def authorisation_status(transaction_ref: str):
    """Return the recorded authorisation decision for a transaction."""
    bank = _authenticated_client()
    if bank is None:
        return _unauthorised()

    record = Authorisation.lookup_authorisation(transaction_ref)
    if record is None:
        return (
            jsonify(
                {
                    "error": "not_found",
                    "message": "No authorisation was found for that transaction reference.",
                }
            ),
            404,
        )

    return jsonify(
        {
            "decision": record.decision,
            "decline_reason": record.decline_reason,
            "authorisation_id": record.authorisation_id,
            "transaction_ref": record.transaction_ref,
            "amount": str(record.amount),
            "currency": record.currency,
            "signature": record.signature,
            "created_at": record.created_at.isoformat() if record.created_at else None,
        }
    )


@bank_blueprint.get("/health")
def health():
    """Lightweight readiness check used during integration testing."""
    return jsonify({"status": "ok", "service": "simulated-bank-a", "bank_code": "BANKA"})
