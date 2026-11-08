from flask import Blueprint, flash, make_response, redirect, render_template, request, session, url_for

from boundary.login_boundary import begin_email_verification, role_required
from boundary.security import client_ip_address
from control.account_control import change_password, update_merchant_profile
from control.merchant_api_control import (
    issue_credential,
    list_credentials,
    revoke_credential,
    rotate_credential,
)
from control.merchant_bank_account_control import (
    SUPPORTED_BANKS,
    add_bank_account,
    has_verified_bank_account,
    list_bank_accounts,
)
from control.merchant_category_control import (
    MERCHANT_BUSINESS_TYPE_LABELS,
    MERCHANT_BUSINESS_TYPE_VALUES,
    MERCHANT_BUSINESS_TYPES,
)
from control.merchant_dashboard_control import load_merchant_dashboard
from control.merchant_transaction_control import (
    TRANSACTION_STATUSES,
    list_merchant_transactions,
)
from control.registration_control import register_merchant
from database import db
from entity.merchant import Merchant
from entity.user import User


merchant_blueprint = Blueprint("merchant", __name__)
MERCHANT_SCREENS = {
    "dashboard",
    "transactions",
    "statistics",
    "settlement",
    "credentials",
    "profile",
}


@merchant_blueprint.route("/register/merchant", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return render_template(
            "register-merchant.html", merchant_business_types=MERCHANT_BUSINESS_TYPES
        )

    result = register_merchant(
        business_name=request.form.get("business_name", ""),
        uen=request.form.get("uen", ""),
        business_type=request.form.get("business_type", ""),
        email=request.form.get("email", ""),
        phone_num=request.form.get("phone_num", ""),
        password=request.form.get("password", ""),
        confirm_password=request.form.get("confirm_password", ""),
        ip_address=client_ip_address(),
    )

    if result.success:
        return begin_email_verification(result.user)

    flash(result.message, "error")
    return render_template(
        "register-merchant.html", merchant_business_types=MERCHANT_BUSINESS_TYPES
    ), 400


def _render_portal(*, screen: str | None = None, revealed_credential=None):
    user = db.session.get(User, session["user_id"])
    merchant = db.session.get(Merchant, session["user_id"])

    if user is None or merchant is None:
        flash("Merchant profile could not be found.", "error")
        session.clear()
        return redirect(url_for("auth.login"))

    business_name = merchant.business_name.strip()
    name_parts = business_name.split()
    initials = "".join(part[0].upper() for part in name_parts[:2]) or "ME"
    requested_screen = screen or request.args.get("screen", "dashboard")
    initial_screen = (
        requested_screen if requested_screen in MERCHANT_SCREENS else "dashboard"
    )
    credentials = list_credentials(user.user_id)
    usable_credentials = [
        credential for credential in credentials if credential.effective_status == "active"
    ]
    active_credential = usable_credentials[0] if usable_credentials else None
    overlapping_credentials = usable_credentials[1:]
    bank_accounts = list_bank_accounts(user.user_id)
    has_verified_settlement_account = has_verified_bank_account(user.user_id)
    transaction_search = request.args.get("transaction_search", "").strip()[:128]
    transaction_status = request.args.get("transaction_status", "").strip().lower()
    if transaction_status not in TRANSACTION_STATUSES:
        transaction_status = ""
    merchant_transactions = list_merchant_transactions(
        user.user_id,
        search=transaction_search,
        status=transaction_status,
    )
    recent_merchant_transactions = (
        merchant_transactions[:5]
        if not transaction_search and not transaction_status
        else list_merchant_transactions(user.user_id, limit=5)
    )
    statistics_date_range = request.args.get("statistics_date_range", "").strip()[:64]
    merchant_dashboard = load_merchant_dashboard(user.user_id)
    merchant_statistics = load_merchant_dashboard(
        user.user_id,
        date_range=statistics_date_range,
    )
    merchant_chart_data = {
        **merchant_dashboard.chart_data("merchant_dashboard"),
        **merchant_statistics.chart_data("merchant_statistics"),
    }

    response = make_response(
        render_template(
            "merchant.html",
            user=user,
            merchant=merchant,
            initials=initials,
            merchant_id=f"MER-{user.user_id:06d}",
            created_date=user.created_at.strftime("%d %b %Y") if user.created_at else "—",
            initial_screen=initial_screen,
            initial_modal=(
                "change-password-modal"
                if request.args.get("modal") == "change-password-modal"
                else ""
            ),
            credentials=credentials,
            active_credential=active_credential,
            overlapping_credentials=overlapping_credentials,
            revealed_credential=revealed_credential,
            bank_accounts=bank_accounts,
            supported_banks=SUPPORTED_BANKS,
            merchant_business_types=MERCHANT_BUSINESS_TYPES,
            merchant_business_type_values=MERCHANT_BUSINESS_TYPE_VALUES,
            merchant_business_type_labels=MERCHANT_BUSINESS_TYPE_LABELS,
            has_verified_settlement_account=has_verified_settlement_account,
            merchant_transactions=merchant_transactions,
            recent_merchant_transactions=recent_merchant_transactions,
            merchant_dashboard=merchant_dashboard,
            merchant_statistics=merchant_statistics,
            merchant_chart_data=merchant_chart_data,
            statistics_date_range=statistics_date_range,
            transaction_statuses=TRANSACTION_STATUSES,
            transaction_search=transaction_search,
            transaction_status=transaction_status,
        )
    )
    if revealed_credential is not None:
        response.headers["Cache-Control"] = "no-store, private"
        response.headers["Pragma"] = "no-cache"
    return response


@merchant_blueprint.get("/merchant")
@role_required("merchant")
def portal():
    return _render_portal()


@merchant_blueprint.post("/merchant/settlement-account")
@role_required("merchant")
def save_settlement_account():
    result = add_bank_account(
        session["user_id"],
        bank_code=request.form.get("bank_code", ""),
        account_number=request.form.get("account_number", ""),
        account_holder_name=request.form.get("account_holder_name", ""),
        ip_address=client_ip_address(),
    )
    flash(result.message, "success" if result.success else "error")
    return redirect(url_for("merchant.portal", screen="settlement"))


@merchant_blueprint.post("/merchant/api-credentials/generate")
@role_required("merchant")
def generate_api_credentials():
    result = issue_credential(
        session["user_id"], ip_address=client_ip_address()
    )
    flash(result.message, "success" if result.success else "error")
    if not result.success:
        return redirect(url_for("merchant.portal", screen="credentials"))
    return _render_portal(screen="credentials", revealed_credential=result.credential)


@merchant_blueprint.post("/merchant/api-credentials/rotate")
@role_required("merchant")
def rotate_api_credentials():
    result = rotate_credential(
        session["user_id"], ip_address=client_ip_address()
    )
    flash(result.message, "success" if result.success else "error")
    if not result.success:
        return redirect(url_for("merchant.portal", screen="credentials"))
    return _render_portal(screen="credentials", revealed_credential=result.credential)


@merchant_blueprint.post("/merchant/api-credentials/<int:key_id>/revoke")
@role_required("merchant")
def revoke_api_credentials(key_id: int):
    result = revoke_credential(
        session["user_id"], key_id, ip_address=client_ip_address()
    )
    flash(result.message, "success" if result.success else "error")
    return redirect(url_for("merchant.portal", screen="credentials"))


@merchant_blueprint.post("/merchant/profile")
@role_required("merchant")
def update_profile():
    result = update_merchant_profile(
        user_id=session["user_id"],
        business_name=request.form.get("business_name", ""),
        uen=request.form.get("uen", ""),
        business_type=request.form.get("business_type", ""),
        email=request.form.get("email", ""),
        phone_num=request.form.get("phone_num", ""),
        ip_address=client_ip_address(),
    )
    flash(result.message, "success" if result.success else "error")
    return redirect(url_for("merchant.portal", screen="profile"))


@merchant_blueprint.post("/merchant/password")
@role_required("merchant")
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
            "merchant.portal",
            screen="profile",
            modal="change-password-modal" if not result.success else None,
        )
    )
