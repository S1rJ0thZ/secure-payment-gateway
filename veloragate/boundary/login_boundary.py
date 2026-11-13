from functools import wraps
from urllib.parse import urlparse

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    make_response,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from boundary.security import (
    client_ip_address,
    establish_authenticated_session,
    prevent_authenticated_page_caching,
    refresh_authenticated_session,
    session_timeout_message,
)
from control.audit_log_control import record_audit_log
from control.login_control import authenticate_user
from control.otp_control import create_otp
from control.registration_control import verify_registration_otp
from database import db
from entity.user import User


login_blueprint = Blueprint("auth", __name__)

ROLE_ENDPOINTS = {
    "customer": "customer.portal",
    "merchant": "merchant.portal",
    "admin": "admin.portal",
}


def _safe_next_path(candidate: str | None) -> str | None:
    """Accept only local absolute paths for post-login redirects."""
    if not candidate:
        return None
    parsed = urlparse(candidate)
    if parsed.scheme or parsed.netloc or not candidate.startswith("/"):
        return None
    return candidate


def _checkout_next_path(candidate: str | None) -> str | None:
    """Return a validated hosted-checkout destination, if supplied."""
    next_path = _safe_next_path(candidate)
    if next_path and next_path.startswith("/checkout/"):
        return next_path
    return None


def _login_rate_limit_identifiers(email: str, ip_address: str | None) -> tuple[str, ...]:
    """Build non-secret keys for one client's login attempt."""
    client_key = f"ip:{ip_address or 'unknown'}"
    normalized_email = email.strip().lower()
    if not normalized_email:
        return (client_key,)
    return client_key, f"ip-account:{ip_address or 'unknown'}:{normalized_email}"


def _rate_limited_login_response(
    *, next_path: str | None, checkout_context: bool, retry_after: int
):
    flash(
        "Too many failed login attempts. Please wait before trying again.",
        "error",
    )
    template = "checkout_login.html" if checkout_context else "login.html"
    response = make_response(
        render_template(template, next_path=next_path),
        429,
    )
    response.headers["Retry-After"] = str(retry_after)
    return response


def begin_email_verification(user: User):
    """Remember the pending account and send it a fresh registration OTP."""
    session.clear()
    session["pending_verification_user_id"] = user.user_id
    session["pending_verification_email"] = user.email

    otp_created, message = create_otp(
        user.user_id, ip_address=client_ip_address()
    )
    flash(message, "success" if otp_created else "error")
    return redirect(url_for("auth.verify_registration"))


def _pending_verification_user() -> User | None:
    user_id = session.get("pending_verification_user_id")
    if user_id is None:
        return None
    return db.session.get(User, user_id)


def role_required(required_role: str):
    """Require an active, signed-in user with the expected database role."""

    def decorator(view):
        @wraps(view)
        def wrapped_view(*args, **kwargs):
            user_id = session.get("user_id")
            if user_id is None:
                flash("Please log in to access that portal.", "info")
                return redirect(url_for("auth.login"))

            timeout_reason = refresh_authenticated_session()
            if timeout_reason is not None:
                flash(session_timeout_message(timeout_reason), "info")
                return redirect(url_for("auth.login"))

            user = db.session.get(User, user_id)
            if user is None:
                session.clear()
                flash("Your session is no longer valid. Please log in again.", "info")
                return redirect(url_for("auth.login"))

            if user.account_status != "active":
                session.clear()
                flash("This account is not active. Contact an administrator.", "error")
                return redirect(url_for("auth.login"))

            if user.role != required_role:
                abort(403)

            # Keep non-authoritative session display data synchronized with the DB.
            session["role"] = user.role
            session["email"] = user.email
            response = make_response(view(*args, **kwargs))
            return prevent_authenticated_page_caching(response)

        return wrapped_view

    return decorator


@login_blueprint.route("/login", methods=["GET", "POST"])
def login():
    requested_next = (
        request.args.get("next")
        if request.method == "GET"
        else request.form.get("next")
    )
    next_path = _safe_next_path(requested_next)
    checkout_context = (
        (
            request.args.get("context")
            if request.method == "GET"
            else request.form.get("context")
        )
        == "checkout"
        and _checkout_next_path(requested_next) is not None
    )

    timeout_reason = refresh_authenticated_session()
    if timeout_reason is not None:
        flash(session_timeout_message(timeout_reason), "info")

    if request.method == "GET":
        if not checkout_context and (
            endpoint := ROLE_ENDPOINTS.get(session.get("role"))
        ):
            return redirect(url_for(endpoint))
        if checkout_context:
            signed_in_user = (
                db.session.get(User, session.get("user_id"))
                if session.get("user_id") is not None
                else None
            )
            if (
                signed_in_user is not None
                and signed_in_user.role == "customer"
                and signed_in_user.account_status == "active"
            ):
                return redirect(next_path)
            return render_template(
                "checkout_login.html",
                next_path=next_path,
            )
        return render_template(
            "login.html", next_path=next_path
        )

    email = request.form.get("email", "")
    ip_address = client_ip_address()
    identifiers = _login_rate_limit_identifiers(email, ip_address)
    limiter = current_app.extensions["login_rate_limiter"]
    retry_after = limiter.retry_after(identifiers)
    if retry_after is not None:
        return _rate_limited_login_response(
            next_path=next_path,
            checkout_context=checkout_context,
            retry_after=retry_after,
        )

    result = authenticate_user(
        email=email,
        password=request.form.get("password", ""),
        ip_address=ip_address,
    )

    if not result.success:
        limiter.record_failure(identifiers)
        if result.user is not None and result.user.account_status == "inactive":
            return begin_email_verification(result.user)
        flash(result.message, "error")
        if next_path:
            return redirect(url_for(
                "auth.login",
                next=next_path,
                context="checkout" if checkout_context else None,
            ))
        return redirect(url_for("auth.login"))

    user = result.user
    limiter.clear(identifiers)
    if checkout_context and user.role != "customer":
        flash("Sign in with a customer account to continue payment.", "error")
        return redirect(url_for(
            "auth.login", next=next_path, context="checkout"
        ))
    endpoint = ROLE_ENDPOINTS[user.role]

    establish_authenticated_session(
        user_id=user.user_id,
        email=user.email,
        role=user.role,
        remember=request.form.get("remember") == "on",
    )

    return redirect(next_path or url_for(endpoint))


@login_blueprint.route("/verify-registration", methods=["GET", "POST"])
def verify_registration():
    user = _pending_verification_user()
    if user is None:
        session.pop("pending_verification_user_id", None)
        session.pop("pending_verification_email", None)
        flash("Start registration or log in to request a verification code.", "info")
        return redirect(url_for("auth.login"))

    if user.account_status == "active":
        session.pop("pending_verification_user_id", None)
        session.pop("pending_verification_email", None)
        flash("Your account is already active. You can log in.", "success")
        return redirect(url_for("auth.login"))

    if request.method == "POST":
        otp = request.form.get("otp", "").strip()
        result = None
        if len(otp) == 6 and otp.isdigit():
            result = verify_registration_otp(
                user_id=user.user_id,
                otp=otp,
                ip_address=client_ip_address(),
            )

        if result is not None and result.success:
            session.pop("pending_verification_user_id", None)
            session.pop("pending_verification_email", None)
            flash(result.message, "success")
            return redirect(url_for("auth.login"))

        flash(
            result.message
            if result is not None
            else "The OTP must contain exactly six digits.",
            "error",
        )
        return render_template(
            "verify-registration.html",
            email=session.get("pending_verification_email", user.email),
        ), 400

    return render_template(
        "verify-registration.html",
        email=session.get("pending_verification_email", user.email),
    )


@login_blueprint.post("/verify-registration/resend")
def resend_registration_otp():
    user = _pending_verification_user()
    if user is None or user.account_status != "inactive":
        flash("There is no inactive account waiting for verification.", "error")
        return redirect(url_for("auth.login"))

    otp_created, message = create_otp(
        user.user_id, ip_address=client_ip_address()
    )
    flash(message, "success" if otp_created else "error")
    return redirect(url_for("auth.verify_registration"))


@login_blueprint.post("/logout")
def logout():
    checkout_next = (
        _checkout_next_path(request.form.get("next"))
        if request.form.get("context") == "checkout"
        else None
    )
    user_id = session.get("user_id")
    if user_id is not None:
        record_audit_log(
            action="logout.succeeded",
            entity_type="user",
            actor_id=user_id,
            target_id=user_id,
            entity_id=user_id,
            ip_address=client_ip_address(),
            metadata={"result": "success"},
        )
    session.clear()
    flash("You have been logged out.", "info")
    if checkout_next:
        return redirect(url_for(
            "auth.login", next=checkout_next, context="checkout"
        ))
    return redirect(url_for("auth.login"))
