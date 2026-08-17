from functools import wraps

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.security import check_password_hash

from database import db


login_blueprint = Blueprint("auth", __name__)

ROLE_ENDPOINTS = {
    "customer": "customer_portal",
    "merchant": "merchant_portal",
    "admin": "admin_portal",
}


def role_required(required_role: str):
    """Require a signed-in user with the expected role for a portal route."""

    def decorator(view):
        @wraps(view)
        def wrapped_view(*args, **kwargs):
            if session.get("user_id") is None:
                flash("Please log in to access that portal.", "info")
                return redirect(url_for("auth.login"))

            if session.get("role") != required_role:
                abort(403)

            return view(*args, **kwargs)

        return wrapped_view

    return decorator


@login_blueprint.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        if endpoint := ROLE_ENDPOINTS.get(session.get("role")):
            return redirect(url_for(endpoint))
        return render_template("login.html")

    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")

    if not email or not password:
        flash("Enter both your email address and password.", "error")
        return redirect(url_for("auth.login"))

    try:
        user = (
            db.session.execute(
                text(
                    """
                    SELECT user_id, email, password_hash, account_status, role
                    FROM users
                    WHERE email = :email
                    LIMIT 1
                    """
                ),
                {"email": email},
            )
            .mappings()
            .first()
        )
    except SQLAlchemyError:
        db.session.rollback()
        flash("Login is temporarily unavailable. Please try again.", "error")
        return redirect(url_for("auth.login"))

    password_is_valid = False
    if user is not None:
        try:
            password_is_valid = check_password_hash(user["password_hash"], password)
        except (TypeError, ValueError):
            password_is_valid = False

    if user is None or not password_is_valid:
        flash("Invalid email address or password.", "error")
        return redirect(url_for("auth.login"))

    if user["account_status"] != "active":
        flash("This account is not active. Contact an administrator.", "error")
        return redirect(url_for("auth.login"))

    endpoint = ROLE_ENDPOINTS.get(user["role"])
    if endpoint is None:
        flash("This account does not have a supported portal role.", "error")
        return redirect(url_for("auth.login"))

    session.clear()
    session["user_id"] = user["user_id"]
    session["email"] = user["email"]
    session["role"] = user["role"]
    session.permanent = request.form.get("remember") == "on"

    return redirect(url_for(endpoint))


@login_blueprint.get("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("auth.login"))
