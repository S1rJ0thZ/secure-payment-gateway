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
from control.registration_control import register_merchant
from database import db
from entity.merchant import Merchant
from entity.user import User


merchant_blueprint = Blueprint("merchant", __name__)
MERCHANT_SCREENS = {
    "dashboard",
    "requests",
    "transactions",
    "statistics",
    "credentials",
    "integration",
    "profile",
}


@merchant_blueprint.route("/register/merchant", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return render_template("register-merchant.html")

    result = register_merchant(
        business_name=request.form.get("business_name", ""),
        registration_num=request.form.get("registration_num", ""),
        business_type=request.form.get("business_type", ""),
        email=request.form.get("email", ""),
        poc=request.form.get("poc", ""),
        phone_num=request.form.get("phone_num", ""),
        password=request.form.get("password", ""),
        confirm_password=request.form.get("confirm_password", ""),
        ip_address=client_ip_address(),
    )

    if result.success:
        return begin_email_verification(result.user)

    flash(result.message, "error")
    return render_template("register-merchant.html"), 400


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
    active_credential = next(
        (credential for credential in credentials if credential.status == "active"),
        None,
    )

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
            revealed_credential=revealed_credential,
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
        registration_num=request.form.get("registration_num", ""),
        business_type=request.form.get("business_type", ""),
        email=request.form.get("email", ""),
        poc=request.form.get("poc", ""),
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
