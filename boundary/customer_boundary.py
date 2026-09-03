from flask import Blueprint, flash, redirect, render_template, request, session, url_for

from boundary.login_boundary import role_required
from control.registration_control import register_customer
from database import db
from entity.customer import Customer
from entity.user import User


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
    user = db.session.get(User, session["user_id"])
    customer = db.session.get(Customer, session["user_id"])

    if user is None or customer is None:
        flash("Customer profile could not be found.", "error")
        return redirect(url_for("auth.logout"))

    full_name = customer.full_name.strip()
    name_parts = full_name.split()
    first_name = name_parts[0] if name_parts else "Customer"
    initials = "".join(part[0].upper() for part in name_parts[:2]) or "CU"

    return render_template(
        "customer.html",
        user=user,
        customer=customer,
        first_name=first_name,
        initials=initials,
        customer_id=f"CUS-{user.user_id:06d}",
        created_date=user.created_at.strftime("%d %b %Y") if user.created_at else "—",
    )
