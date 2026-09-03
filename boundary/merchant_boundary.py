from flask import Blueprint, flash, redirect, render_template, request, session, url_for

from boundary.login_boundary import role_required
from control.registration_control import register_merchant
from database import db
from entity.merchant import Merchant
from entity.user import User


merchant_blueprint = Blueprint("merchant", __name__)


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
    )

    if result.success:
        flash(result.message, "success")
        return redirect(url_for("auth.login"))

    flash(result.message, "error")
    return render_template("register-merchant.html"), 400


@merchant_blueprint.get("/merchant")
@role_required("merchant")
def portal():
    user = db.session.get(User, session["user_id"])
    merchant = db.session.get(Merchant, session["user_id"])

    if user is None or merchant is None:
        flash("Merchant profile could not be found.", "error")
        return redirect(url_for("auth.logout"))

    business_name = merchant.business_name.strip()
    name_parts = business_name.split()
    initials = "".join(part[0].upper() for part in name_parts[:2]) or "ME"

    return render_template(
        "merchant.html",
        user=user,
        merchant=merchant,
        initials=initials,
        merchant_id=f"MER-{user.user_id:06d}",
        created_date=user.created_at.strftime("%d %b %Y") if user.created_at else "—",
    )
