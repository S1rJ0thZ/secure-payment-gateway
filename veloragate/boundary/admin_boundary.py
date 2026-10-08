from flask import Blueprint, flash, redirect, render_template, request, session, url_for

from boundary.login_boundary import role_required
from boundary.security import client_ip_address
from control.account_control import change_password, update_admin_profile
from control.admin_account_control import (
    ACCOUNT_ROLES,
    ACCOUNT_STATUSES,
    list_admin_accounts,
)
from control.admin_service_control import APPROVED_BANKS
from control.admin_transaction_control import (
    BANK_SERVICES,
    FRAUD_DECISIONS,
    TRANSACTION_STATUSES,
    list_admin_transactions,
)
from control.audit_log_control import list_audit_entity_types, list_audit_logs
from database import db
from entity.admin import Admin
from entity.user import User


admin_blueprint = Blueprint("admin", __name__)
ADMIN_SCREENS = {
    "dashboard",
    "accounts",
    "services",
    "transactions",
    "fraud",
    "reports",
    "audit",
    "profile",
}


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
    requested_screen = request.args.get("screen", "dashboard")
    initial_screen = (
        requested_screen if requested_screen in ADMIN_SCREENS else "dashboard"
    )
    audit_search = request.args.get("audit_search", "").strip()
    audit_role = request.args.get("audit_role", "").strip().lower()
    audit_entity_type = request.args.get("audit_entity_type", "").strip()
    account_search = request.args.get("account_search", "").strip()
    account_role = request.args.get("account_role", "").strip().lower()
    account_status = request.args.get("account_status", "").strip().lower()
    transaction_search = request.args.get("transaction_search", "").strip()
    transaction_status = request.args.get("transaction_status", "").strip().lower()
    transaction_fraud = request.args.get("transaction_fraud", "").strip().lower()
    transaction_service = request.args.get("transaction_service", "").strip().upper()
    transaction_date_range = request.args.get("transaction_date_range", "").strip()
    transaction_min_amount = request.args.get("transaction_min_amount", "").strip()
    transaction_max_amount = request.args.get("transaction_max_amount", "").strip()

    return render_template(
        "admin.html",
        user=user,
        admin=admin,
        initials=initials,
        admin_id=f"ADM-{user.user_id:06d}",
        created_date=user.created_at.strftime("%d %b %Y") if user.created_at else "—",
        initial_screen=initial_screen,
        initial_modal=(
            "change-password-modal"
            if request.args.get("modal") == "change-password-modal"
            else ""
        ),
        audit_logs=list_audit_logs(
            search=audit_search,
            actor_role=audit_role,
            entity_type=audit_entity_type,
        ),
        audit_entity_types=list_audit_entity_types(),
        audit_search=audit_search,
        audit_role=audit_role,
        audit_entity_type=audit_entity_type,
        admin_accounts=list_admin_accounts(
            search=account_search,
            role=account_role,
            status=account_status,
        ),
        account_roles=ACCOUNT_ROLES,
        account_statuses=ACCOUNT_STATUSES,
        account_search=account_search,
        account_role=account_role,
        account_status=account_status,
        approved_banks=APPROVED_BANKS,
        admin_transactions=list_admin_transactions(
            search=transaction_search,
            status=transaction_status,
            fraud_decision=transaction_fraud,
            service=transaction_service,
            date_range=transaction_date_range,
            min_amount=transaction_min_amount,
            max_amount=transaction_max_amount,
        ),
        transaction_statuses=TRANSACTION_STATUSES,
        fraud_decisions=FRAUD_DECISIONS,
        bank_services=BANK_SERVICES,
        transaction_search=transaction_search,
        transaction_status=transaction_status,
        transaction_fraud=transaction_fraud,
        transaction_service=transaction_service,
        transaction_date_range=transaction_date_range,
        transaction_min_amount=transaction_min_amount,
        transaction_max_amount=transaction_max_amount,
    )


@admin_blueprint.post("/admin/profile")
@role_required("admin")
def update_profile():
    result = update_admin_profile(
        user_id=session["user_id"],
        admin_name=request.form.get("admin_name", ""),
        email=request.form.get("email", ""),
        phone_num=request.form.get("phone_num", ""),
        ip_address=client_ip_address(),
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
        ip_address=client_ip_address(),
    )
    flash(result.message, "success" if result.success else "error")
    return redirect(
        url_for(
            "admin.portal",
            screen="profile",
            modal="change-password-modal" if not result.success else None,
        )
    )
