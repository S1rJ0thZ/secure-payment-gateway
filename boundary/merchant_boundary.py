from flask import Blueprint, flash, redirect, render_template, request, url_for

from boundary.login_boundary import role_required
from control.registration_control import register_merchant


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
    return render_template("merchant.html")
