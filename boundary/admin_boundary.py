from flask import Blueprint, flash, redirect, render_template, request, session, url_for

from boundary.login_boundary import role_required
from control.account_control import change_password, update_admin_profile
from database import db
from entity.admin import Admin
from entity.user import User


admin_blueprint = Blueprint("admin", __name__)


@admin_blueprint.get("/admin")
@role_required("admin")
def portal():
    user = db.session.get(User, session["user_id"])
    admin = db.session.get(Admin, session["user_id"])

    if user is None or admin is None:
        flash("Administrator profile could not be found.", "error")
        session.clear()
        return redirect(url_for("auth.login"))

    name_parts = admin.admin_name.strip().split()
    initials = "".join(part[0].upper() for part in name_parts[:2]) or "AD"

    return render_template(
        "admin.html",
        user=user,
        admin=admin,
        initials=initials,
        admin_id=f"ADM-{user.user_id:06d}",
        created_date=user.created_at.strftime("%d %b %Y") if user.created_at else "—",
        initial_screen="profile" if request.args.get("screen") == "profile" else "dashboard",
        initial_modal=(
            "change-password-modal"
            if request.args.get("modal") == "change-password-modal"
            else ""
        ),
    )


@admin_blueprint.post("/admin/profile")
@role_required("admin")
def update_profile():
    result = update_admin_profile(
        user_id=session["user_id"],
        admin_name=request.form.get("admin_name", ""),
        email=request.form.get("email", ""),
        phone_num=request.form.get("phone_num", ""),
    )
    flash(result.message, "success" if result.success else "error")
    return redirect(url_for("admin.portal", screen="profile"))


@admin_blueprint.post("/admin/password")
@role_required("admin")
def update_password():
    result = change_password(
        user_id=session["user_id"],
        current_password=request.form.get("current_password", ""),
        new_password=request.form.get("new_password", ""),
        confirm_password=request.form.get("confirm_password", ""),
    )
    flash(result.message, "success" if result.success else "error")
    return redirect(
        url_for(
            "admin.portal",
            screen="profile",
            modal="change-password-modal" if not result.success else None,
        )
    )
