import hmac
import secrets

from flask import abort, request, session


_CSRF_SESSION_KEY = "_csrf_token"

# Machine facing blueprints authenticate with per request credentials rather
# than a session cookie. CSRF defends against a browser being tricked into
# replaying its cookie, so it does not apply to these and would block
# legitimate server to server calls.
CSRF_EXEMPT_BLUEPRINTS = {"bank"}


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

    if request.blueprint in CSRF_EXEMPT_BLUEPRINTS:
        return

    expected = session.get(_CSRF_SESSION_KEY)
    supplied = request.form.get("_csrf_token") or request.headers.get("X-CSRF-Token")
    if not expected or not supplied or not hmac.compare_digest(expected, supplied):
        abort(400, description="Invalid or missing CSRF token.")
