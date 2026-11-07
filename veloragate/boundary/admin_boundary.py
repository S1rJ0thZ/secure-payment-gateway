from flask import Blueprint, flash, jsonify, redirect, render_template, request, session, url_for

from boundary.login_boundary import role_required
from boundary.security import client_ip_address
from control.account_control import change_password, update_admin_profile
from control.admin_account_control import (
    ACCOUNT_ROLES,
    ACCOUNT_STATUSES,
    list_admin_accounts,
    set_admin_account_status,
)
from control.admin_dashboard_control import load_admin_dashboard
from control.admin_report_control import (
    REPORT_STATUSES,
    REPORT_TYPES,
    list_report_merchants,
    load_admin_report,
    normalize_report_type,
)
from control.admin_service_control import APPROVED_BANKS
from control.admin_transaction_control import (
    BANK_SERVICES,
    FRAUD_DECISIONS,
    TRANSACTION_STATUSES,
    list_admin_transactions,
)
from control.audit_log_control import (
    list_audit_entity_types,
    list_audit_logs,
    record_audit_log,
)
from control.fraud_learning_control import gateway_fraud_performance
from control.fraud_rule_control import (
    load_fraud_rule_configuration,
    normalise_fraud_rule_configuration,
    save_fraud_rule_configuration,
)
from control.payment_control import resolve_flagged_card_payment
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
    report_generated = request.args.get("generate_report") == "1"
    report_type = normalize_report_type(
        request.args.get("report_type", "transactional").strip().lower()
    )
    report_date_range = request.args.get("report_date_range", "").strip()[:64]
    report_merchant = request.args.get("report_merchant", "").strip()[:20]
    report_bank = request.args.get("report_bank", "").strip().upper()[:20]
    report_status = request.args.get("report_status", "").strip().lower()[:20]
    admin_report = (
        load_admin_report(
            report_type=report_type,
            date_range=report_date_range,
            merchant_id=report_merchant,
            bank=report_bank,
            status_filter=report_status,
        )
        if report_generated
        else None
    )
    fraud_rule_configuration = load_fraud_rule_configuration()
    # What the model is doing on live traffic, to sit beside the held-out
    # test scores on the fraud screen. Returns None rather than raising if
    # it cannot be computed, so the screen always renders.
    fraud_live_performance = gateway_fraud_performance(days=30)

    return render_template(
        "admin.html",
        user=user,
        admin=admin,
        initials=initials,
        admin_id=f"ADM-{user.user_id:06d}",
        created_date=user.created_at.strftime("%d %b %Y") if user.created_at else "—",
        dashboard=load_admin_dashboard(),
        admin_report=admin_report,
        report_generated=report_generated,
        report_types=REPORT_TYPES,
        report_statuses=REPORT_STATUSES,
        report_merchants=list_report_merchants(),
        report_type=report_type,
        report_date_range=report_date_range,
        report_merchant=report_merchant,
        report_bank=report_bank,
        report_status=report_status,
        fraud_rule_configuration=fraud_rule_configuration,
        fraud_live_performance=fraud_live_performance,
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


@admin_blueprint.post("/admin/fraud-rules")
@role_required("admin")
def update_fraud_rules():
    configuration = normalise_fraud_rule_configuration(request.get_json(silent=True))
    if configuration is None:
        return jsonify(
            error="invalid_fraud_rules",
            message="The supplementary fraud-rule configuration is invalid.",
        ), 400
    saved = save_fraud_rule_configuration(
        configuration.as_dict(),
        actor_id=session["user_id"],
        ip_address=client_ip_address(),
    )
    if saved is None:
        return jsonify(
            error="fraud_rules_unavailable",
            message="The supplementary fraud rules could not be saved.",
        ), 503
    return jsonify(
        message="Supplementary fraud rules saved and enabled for new payments.",
        configuration=saved.as_dict(),
        active_count=saved.active_count,
    )


@admin_blueprint.post("/admin/fraud-rules/reset")
@role_required("admin")
def reset_fraud_rules():
    saved = save_fraud_rule_configuration(
        {},
        actor_id=session["user_id"],
        ip_address=client_ip_address(),
        reset=True,
    )
    if saved is None:
        return jsonify(
            error="fraud_rules_unavailable",
            message="The supplementary fraud rules could not be reset.",
        ), 503
    return jsonify(
        message="Supplementary fraud rules reset and disabled.",
        configuration=saved.as_dict(),
        active_count=0,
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


@admin_blueprint.post("/admin/accounts/<int:user_id>/status")
@role_required("admin")
def update_account_status(user_id: int):
    requested_status = request.form.get("status", "").strip().lower()
    result = set_admin_account_status(
        user_id=user_id,
        status=requested_status,
        actor_id=session["user_id"],
    )
    record_audit_log(
        action="account.status_updated",
        entity_type="user",
        actor_id=session["user_id"],
        target_id=user_id,
        entity_id=user_id,
        ip_address=client_ip_address(),
        metadata={
            "result": "success" if result.success else "failed",
            "changed": result.changed,
            "role": result.role,
            "previous_status": result.previous_status,
            "requested_status": requested_status,
            "account_status": result.status,
        },
    )
    flash(result.message, "success" if result.success else "error")
    return redirect(url_for("admin.portal", screen="accounts"))


@admin_blueprint.post("/admin/transactions/<transaction_ref>/review")
@role_required("admin")
def review_transaction(transaction_ref: str):
    action = request.form.get("action", "").strip().lower()
    result = resolve_flagged_card_payment(
        transaction_ref=transaction_ref,
        action=action,
    )
    action_succeeded = result.review_resolved
    record_audit_log(
        action=f"payment.fraud_review_{action or 'invalid'}",
        entity_type="transaction",
        actor_id=session["user_id"],
        target_id=result.transaction.merchant_id if result.transaction else None,
        entity_id=transaction_ref,
        ip_address=client_ip_address(),
        metadata={
            "result": "success" if action_succeeded else "failed",
            "payment_status": result.status,
        },
    )
    flash_category = (
        "success"
        if action_succeeded and (action == "reject" or result.success)
        else "info"
        if action_succeeded
        else "error"
    )
    flash(result.message, flash_category)
    return redirect(url_for("admin.portal", screen="transactions"))
