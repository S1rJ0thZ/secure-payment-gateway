from flask import Blueprint, flash, redirect, render_template, request, url_for

from boundary.login_boundary import role_required


customer_blueprint = Blueprint("customer", __name__)


@customer_blueprint.route("/register/customer", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        flash("Customer registration backend is not connected yet.", "info")
        return redirect(url_for("customer.register"))
    return render_template("register-customer.html")


@customer_blueprint.get("/customer")
@role_required("customer")
def portal():
    return render_template("customer.html")
