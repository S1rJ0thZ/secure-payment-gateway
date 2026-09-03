from functools import wraps

from flask import (
    Blueprint,
    abort,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from control.login_control import authenticate_user
from database import db
from entity.user import User


login_blueprint = Blueprint("auth", __name__)

ROLE_ENDPOINTS = {
    "customer": "customer.portal",
    "merchant": "merchant.portal",
    "admin": "admin.portal",
}


def role_required(required_role: str):
    """Require an active, signed-in user with the expected database role."""

    def decorator(view):
        @wraps(view)
        def wrapped_view(*args, **kwargs):
            user_id = session.get("user_id")
            if user_id is None:
                flash("Please log in to access that portal.", "info")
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
            return view(*args, **kwargs)

        return wrapped_view

    return decorator


@login_blueprint.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        if endpoint := ROLE_ENDPOINTS.get(session.get("role")):
            return redirect(url_for(endpoint))
        return render_template("login.html")

    result = authenticate_user(
        email=request.form.get("email", ""),
        password=request.form.get("password", ""),
    )

    if not result.success:
        flash(result.message, "error")
        return redirect(url_for("auth.login"))

    user = result.user
    endpoint = ROLE_ENDPOINTS[user.role]

    session.clear()
    session["user_id"] = user.user_id
    session["email"] = user.email
    session["role"] = user.role
    session.permanent = request.form.get("remember") == "on"

    return redirect(url_for(endpoint))


@login_blueprint.post("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("auth.login"))
