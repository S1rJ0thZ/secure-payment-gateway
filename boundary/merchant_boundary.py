from flask import Blueprint, flash, redirect, render_template, request, url_for

from boundary.login_boundary import role_required


merchant_blueprint = Blueprint("merchant", __name__)


@merchant_blueprint.route("/register/merchant", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        flash("Merchant registration backend is not connected yet.", "info")
        return redirect(url_for("merchant.register"))
    return render_template("register-merchant.html")


@merchant_blueprint.get("/merchant")
@role_required("merchant")
def portal():
    return render_template("merchant.html")
