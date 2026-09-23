from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from bcrypt import checkpw      # Use slower hash to slow down offline dictionary attacks
'''
from werkzeug.security import check_password_hash
'''

from control.audit_log_control import record_audit_log
from database import db
from entity.user import User


@dataclass(frozen=True)
class LoginResult:
    success: bool
    message: str
    user: User | None = None


def _login_result(
    *,
    success: bool,
    message: str,
    user: User | None,
    ip_address: str | None,
    reason: str,
) -> LoginResult:
    record_audit_log(
        action="login.succeeded" if success else "login.failed",
        entity_type="user",
        actor_id=user.user_id if success and user is not None else None,
        target_id=user.user_id if user is not None else None,
        entity_id=user.user_id if user is not None else None,
        ip_address=ip_address,
        metadata={
            "result": "success" if success else "failure",
            "reason": reason,
            **({"role": user.role} if user is not None else {}),
        },
    )
    return LoginResult(success, message, user)


def authenticate_user(
    email: str, password: str, ip_address: str | None = None
) -> LoginResult:
    """Validate credentials and account state without handling HTTP concerns."""
    normalized_email = email.strip().lower()

    if not normalized_email or not password:
        return _login_result(
            success=False,
            message="Enter both your email address and password.",
            user=None,
            ip_address=ip_address,
            reason="missing_credentials",
        )

    try:
        user = db.session.execute(
            select(User).where(User.email == normalized_email)
        ).scalar_one_or_none()
    except SQLAlchemyError:
        db.session.rollback()
        return LoginResult(False, "Login is temporarily unavailable. Please try again.")

    if user is None:
        return _login_result(
            success=False,
            message="Invalid email address or password.",
            user=None,
            ip_address=ip_address,
            reason="unknown_account",
        )

    try:
        # Hash password and compare
        password_is_valid = checkpw(password.encode("utf-8"), user.password_hash.encode("utf-8"))       # Old werkzeug hash validation: check_password_hash(user.password_hash, password)
    except (TypeError, ValueError):
        password_is_valid = False

    if not password_is_valid:
        return _login_result(
            success=False,
            message="Invalid email address or password.",
            user=user,
            ip_address=ip_address,
            reason="invalid_password",
        )

    if user.account_status != "active":
        if user.account_status == "inactive":
            return _login_result(
                success=False,
                message="Verify your email before logging in.",
                user=user,
                ip_address=ip_address,
                reason="inactive_account",
            )
        return _login_result(
            success=False,
            message="This account is not active. Contact an administrator.",
            user=user,
            ip_address=ip_address,
            reason="unavailable_account",
        )

    if user.role not in {"customer", "merchant", "admin"}:
        return _login_result(
            success=False,
            message="This account does not have a supported portal role.",
            user=user,
            ip_address=ip_address,
            reason="unsupported_role",
        )

    return _login_result(
        success=True,
        message="Login successful.",
        user=user,
        ip_address=ip_address,
        reason="authenticated",
    )
