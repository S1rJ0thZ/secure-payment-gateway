from flask import Blueprint, render_template

from boundary.login_boundary import role_required


admin_blueprint = Blueprint("admin", __name__)


@admin_blueprint.get("/admin")
@role_required("admin")
def portal():
    return render_template("admin.html")
