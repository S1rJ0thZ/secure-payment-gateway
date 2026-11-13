import hmac
import secrets
import time

from flask import Response, abort, current_app, request, session


_CSRF_SESSION_KEY = "_csrf_token"
_AUTHENTICATED_AT_SESSION_KEY = "_authenticated_at"
_LAST_ACTIVITY_SESSION_KEY = "_last_activity_at"


def prevent_authenticated_page_caching(response: Response) -> Response:
    """Keep protected content out of browser and intermediary caches."""
    response.headers["Cache-Control"] = "no-store, no-cache, private, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


def establish_authenticated_session(
    *, user_id: int, email: str, role: str, remember: bool
) -> None:
    """Start a browser login with explicit idle and absolute timestamps."""
    now = time.time()
    session.clear()
    session.permanent = remember
    session["user_id"] = user_id
    session["email"] = email
    session["role"] = role
    session[_AUTHENTICATED_AT_SESSION_KEY] = now
    session[_LAST_ACTIVITY_SESSION_KEY] = now


def refresh_authenticated_session(*, now: float | None = None) -> str | None:
    """Refresh an active login or clear it and return its expiry reason."""
    if session.get("user_id") is None:
        return None

    current_time = time.time() if now is None else now
    try:
        authenticated_at = float(session[_AUTHENTICATED_AT_SESSION_KEY])
        last_activity_at = float(session[_LAST_ACTIVITY_SESSION_KEY])
    except (KeyError, TypeError, ValueError):
        session.clear()
        return "invalid"

    # Reject impossible future timestamps instead of extending a signed-in
    # session if a server clock or session payload is corrupted.
    if authenticated_at > current_time + 60 or last_activity_at > current_time + 60:
        session.clear()
        return "invalid"

    absolute_lifetime = current_app.permanent_session_lifetime.total_seconds()
    if current_time - authenticated_at >= absolute_lifetime:
        session.clear()
        return "absolute"

    idle_timeout = current_app.config["SESSION_IDLE_TIMEOUT_SECONDS"]
    if current_time - last_activity_at >= idle_timeout:
        session.clear()
        return "idle"

    session[_LAST_ACTIVITY_SESSION_KEY] = current_time
    return None


def session_timeout_message(reason: str) -> str:
    if reason == "idle":
        return "You were signed out due to inactivity. Please log in again."
    if reason == "absolute":
        return "Your session reached its 30-day limit. Please log in again."
    return "Your session is no longer valid. Please log in again."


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
