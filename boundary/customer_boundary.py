from flask import Blueprint, flash, redirect, render_template, request, url_for

from boundary.login_boundary import role_required
from control.registration_control import register_customer


customer_blueprint = Blueprint("customer", __name__)


@customer_blueprint.route("/register/customer", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return render_template("register-customer.html")

    result = register_customer(
        full_name=request.form.get("full_name", ""),
        email=request.form.get("email", ""),
        phone_num=request.form.get("phone_num", ""),
        password=request.form.get("password", ""),
        confirm_password=request.form.get("confirm_password", ""),
        accepted_terms=request.form.get("terms") == "on",
    )

    if result.success:
        flash(result.message, "success")
        return redirect(url_for("auth.login"))

    flash(result.message, "error")
    return render_template("register-customer.html"), 400


@customer_blueprint.get("/customer")
@role_required("customer")
def portal():
    return render_template("customer.html")
