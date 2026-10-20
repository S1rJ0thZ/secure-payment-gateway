from datetime import date
from urllib.parse import urlparse

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from sqlalchemy.exc import SQLAlchemyError

from boundary.login_boundary import begin_email_verification, role_required
from boundary.security import client_ip_address
from control.account_control import change_password, update_customer_profile
from control.customer_dashboard_control import load_customer_dashboard
from control.customer_transaction_control import list_customer_transactions
from control.merchant_transaction_control import TRANSACTION_STATUSES
from control.payment_control import (
    disable_vault_card,
    list_active_vault_cards,
    validate_card_payload,
    vault_card,
)
from control.registration_control import register_customer
from database import db
from entity.customer import Customer
from entity.user import User


customer_blueprint = Blueprint("customer", __name__)


def _years_ago(years: int) -> date:
    """Return today's date a number of years ago, clamping leap day."""
    today = date.today()
    try:
        return today.replace(year=today.year - years)
    except ValueError:
        return today.replace(year=today.year - years, day=28)


def _registration_template():
    return render_template(
        "register-customer.html",
        youngest_birth_date=_years_ago(18).isoformat(),
        oldest_birth_date=_years_ago(120).isoformat(),
    )


def _safe_local_return_path(value: str | None) -> str | None:
    """Allow payment-method setup to return only to an internal checkout URL."""
    if not value:
        return None
    parsed = urlparse(value)
    if parsed.scheme or parsed.netloc or not value.startswith("/") or value.startswith("//"):
        return None
    return value


@customer_blueprint.route("/register/customer", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return _registration_template()

    result = register_customer(
        full_name=request.form.get("full_name", ""),
        birth_date=request.form.get("birth_date", ""),
        email=request.form.get("email", ""),
        phone_num=request.form.get("phone_num", ""),
        password=request.form.get("password", ""),
        confirm_password=request.form.get("confirm_password", ""),
        accepted_terms=request.form.get("terms") == "on",
        ip_address=client_ip_address(),
    )

    if result.success:
        return begin_email_verification(result.user)

    flash(result.message, "error")
    return _registration_template(), 400


@customer_blueprint.get("/customer")
@role_required("customer")
def portal():
    user = db.session.get(User, session["user_id"])
    customer = db.session.get(Customer, session["user_id"])

    if user is None or customer is None:
        flash("Customer profile could not be found.", "error")
        session.clear()
        return redirect(url_for("auth.login"))

    full_name = customer.full_name.strip()
    name_parts = full_name.split()
    first_name = name_parts[0] if name_parts else "Customer"
    initials = "".join(part[0].upper() for part in name_parts[:2]) or "CU"

    requested_screen = request.args.get("screen")
    initial_screen = (
        requested_screen
        if requested_screen in {"dashboard", "history", "profile", "payment-methods"}
        else "dashboard"
    )
    transaction_search = request.args.get("customer_transaction_search", "").strip()[:128]
    transaction_status = request.args.get("customer_transaction_status", "").strip().lower()
    if transaction_status not in TRANSACTION_STATUSES:
        transaction_status = ""
    customer_transactions = list_customer_transactions(
        user.user_id,
        search=transaction_search,
        status=transaction_status,
    )
    recent_customer_transactions = (
        customer_transactions[:5]
        if not transaction_search and not transaction_status
        else list_customer_transactions(user.user_id, limit=5)
    )

    return render_template(
        "customer.html",
        user=user,
        customer=customer,
        first_name=first_name,
        initials=initials,
        customer_id=f"CUS-{user.user_id:06d}",
        created_date=user.created_at.strftime("%d %b %Y") if user.created_at else "—",
        initial_screen=initial_screen,
        customer_dashboard=load_customer_dashboard(user.user_id),
        customer_transactions=customer_transactions,
        recent_customer_transactions=recent_customer_transactions,
        transaction_statuses=TRANSACTION_STATUSES,
        customer_transaction_search=transaction_search,
        customer_transaction_status=transaction_status,
        vault_cards=list_active_vault_cards(user.user_id),
        payment_methods_return_to=_safe_local_return_path(request.args.get("return_to")),
        initial_modal=(
            "change-password-modal"
            if request.args.get("modal") == "change-password-modal"
            else ""
        ),
    )


@customer_blueprint.post("/customer/profile")
@role_required("customer")
def update_profile():
    result = update_customer_profile(
        user_id=session["user_id"],
        full_name=request.form.get("full_name", ""),
        email=request.form.get("email", ""),
        phone_num=request.form.get("phone_num", ""),
        ip_address=client_ip_address(),
    )
    flash(result.message, "success" if result.success else "error")
    return redirect(url_for("customer.portal", screen="profile"))


@customer_blueprint.post("/customer/payment-methods")
@role_required("customer")
def add_payment_method():
    """Vault a test card from the gateway-owned customer portal only."""
    return_to = _safe_local_return_path(request.form.get("return_to"))

    # Validate card payload
    valid, message, card = validate_card_payload(
        card_number=request.form.get("card_number"),
        exp_month=request.form.get("exp_month"),
        exp_year=request.form.get("exp_year"),
        cvc=request.form.get("cvc"),
    )
    if not valid or card is None:
        flash(message, "error")
        return redirect(
            return_to
            or url_for("customer.portal", screen="payment-methods")
        )

    # Encrypt and store card in secure vault
    try:
        vault_card(
            customer_id=session["user_id"],
            pan=str(card["pan"]),
            exp_month=int(card["month"]),
            exp_year=int(card["year"]),
        )
        db.session.commit()
    except (RuntimeError, SQLAlchemyError):
        db.session.rollback()
        flash("Your test card could not be saved. Please try again.", "error")
        return redirect(
            return_to
            or url_for("customer.portal", screen="payment-methods")
        )

    flash("Test card saved. Its security code was not retained.", "success")
    return redirect(return_to or url_for("customer.portal", screen="payment-methods"))


@customer_blueprint.post("/customer/payment-methods/<token_id>/disable")
@role_required("customer")
def disable_payment_method(token_id: str):
    return_to = _safe_local_return_path(request.form.get("return_to"))
    if disable_vault_card(customer_id=session["user_id"], token_id=token_id):
        flash("Saved payment method removed.", "success")
    else:
        flash("That payment method could not be removed.", "error")
    return redirect(return_to or url_for("customer.portal", screen="payment-methods"))


@customer_blueprint.post("/customer/password")
@role_required("customer")
def update_password():
    result = change_password(
        user_id=session["user_id"],
        current_password=request.form.get("current_password", ""),
        new_password=request.form.get("new_password", ""),
        confirm_password=request.form.get("confirm_password", ""),
        ip_address=client_ip_address(),
    )
    flash(result.message, "success" if result.success else "error")
    return redirect(
        url_for(
            "customer.portal",
            screen="profile",
            modal="change-password-modal" if not result.success else None,
        )
    )
