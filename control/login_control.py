from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.security import check_password_hash

from database import db
from entity.user import User


@dataclass(frozen=True)
class LoginResult:
    success: bool
    message: str
    user: User | None = None


def authenticate_user(email: str, password: str) -> LoginResult:
    """Validate credentials and account state without handling HTTP concerns."""
    normalized_email = email.strip().lower()

    if not normalized_email or not password:
        return LoginResult(False, "Enter both your email address and password.")

    try:
        user = db.session.execute(
            select(User).where(User.email == normalized_email)
        ).scalar_one_or_none()
    except SQLAlchemyError:
        db.session.rollback()
        return LoginResult(False, "Login is temporarily unavailable. Please try again.")

    if user is None:
        return LoginResult(False, "Invalid email address or password.")

    try:
        password_is_valid = check_password_hash(user.password_hash, password)
    except (TypeError, ValueError):
        password_is_valid = False

    if not password_is_valid:
        return LoginResult(False, "Invalid email address or password.")

    if user.account_status != "active":
        return LoginResult(False, "This account is not active. Contact an administrator.")

    if user.role not in {"customer", "merchant", "admin"}:
        return LoginResult(False, "This account does not have a supported portal role.")

    return LoginResult(True, "Login successful.", user)
