import hmac
import secrets

from flask import abort, request, session


_CSRF_SESSION_KEY = "_csrf_token"


def client_ip_address() -> str | None:
    """Return the directly connected client address for audit records."""
    return request.remote_addr


def csrf_token() -> str:
    """Return the current session's CSRF token, creating one when needed."""
    token = session.get(_CSRF_SESSION_KEY)
    if not token:
        token = secrets.token_urlsafe(32)
        session[_CSRF_SESSION_KEY] = token
    return token


def validate_csrf() -> None:
    """Reject unsafe requests whose submitted CSRF token is missing or invalid."""
    if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
        return

    # Merchant-to-gateway requests are authenticated with a client ID and secret,
    # not a browser session.  They therefore cannot carry a session CSRF token.
    # Keep this exception deliberately narrow: the hosted checkout confirmation is
    # a browser form and remains CSRF protected.
    if request.endpoint in {
        "payment.create_payment_intent",
        "payment.merchant_reconcile_transaction",
        "merchant_fraud.report_outcome",
    }:
        return

    expected = session.get(_CSRF_SESSION_KEY)
    supplied = request.form.get("_csrf_token") or request.headers.get("X-CSRF-Token")
    if not expected or not supplied or not hmac.compare_digest(expected, supplied):
        abort(400, description="Invalid or missing CSRF token.")
