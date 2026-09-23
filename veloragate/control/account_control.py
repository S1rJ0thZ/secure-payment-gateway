import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from werkzeug.security import check_password_hash, generate_password_hash
import bcrypt       # Change the password hashing algo (Better against offline dictionary attacks)

from control.acra_control import verify_acra_business
from control.audit_log_control import record_audit_log
from database import db
from entity.admin import Admin
from entity.customer import Customer
from entity.merchant import Merchant
from entity.user import User


_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@dataclass(frozen=True)
class AccountResult:
    success: bool
    message: str


def _clean(value: str | None) -> str:
    return (value or "").strip()


def _validate_contact(email: str, phone_num: str) -> str | None:
    if not email:
        return "Email address is required."
    if len(email) > 255 or not _EMAIL_RE.fullmatch(email):
        return "Enter a valid email address."
    if len(phone_num) > 20:
        return "Phone number must be 20 characters or fewer."
    return None


def _email_is_taken_by_another_user(email: str, user_id: int) -> bool:
    return (
        db.session.execute(
            select(User.user_id).where(User.email == email, User.user_id != user_id)
        ).scalar_one_or_none()
        is not None
    )


def update_customer_profile(
    *,
    user_id: int,
    full_name: str,
    email: str,
    phone_num: str,
    ip_address: str | None = None,
) -> AccountResult:
    full_name = _clean(full_name)
    email = _clean(email).lower()
    phone_num = _clean(phone_num)

    if not full_name:
        return AccountResult(False, "Full name is required.")
    if len(full_name) > 150:
        return AccountResult(False, "Full name must be 150 characters or fewer.")
    if error := _validate_contact(email, phone_num):
        return AccountResult(False, error)

    try:
        user = db.session.get(User, user_id)
        customer = db.session.get(Customer, user_id)
        if user is None or customer is None or user.role != "customer":
            return AccountResult(False, "Customer account could not be found.")
        if _email_is_taken_by_another_user(email, user_id):
            return AccountResult(False, "An account with that email address already exists.")

        user.email = email
        user.phone_num = phone_num or None
        customer.full_name = full_name
        db.session.commit()
        record_audit_log(
            action="profile.updated",
            entity_type="user",
            actor_id=user_id,
            target_id=user_id,
            entity_id=user_id,
            ip_address=ip_address,
            metadata={"role": "customer", "result": "success"},
        )
        return AccountResult(True, "Profile updated successfully.")
    except IntegrityError:
        db.session.rollback()
        return AccountResult(False, "Those profile details conflict with another account.")
    except SQLAlchemyError:
        db.session.rollback()
        return AccountResult(False, "Profile update is temporarily unavailable. Please try again.")


def update_merchant_profile(
    *,
    user_id: int,
    business_name: str,
    uen: str,
    business_type: str,
    email: str,
    poc: str,
    phone_num: str,
    ip_address: str | None = None,
) -> AccountResult:
    business_name = _clean(business_name)
    uen = _clean(uen).upper()
    business_type = _clean(business_type)
    email = _clean(email).lower()
    poc = _clean(poc)
    phone_num = _clean(phone_num)

    if not business_name:
        return AccountResult(False, "Business name is required.")
    if len(business_name) > 200:
        return AccountResult(False, "Business name must be 200 characters or fewer.")
    if not uen:
        return AccountResult(False, "UEN is required.")
    if len(uen) > 100:
        return AccountResult(False, "UEN must be 100 characters or fewer.")
    if not business_type:
        return AccountResult(False, "Business type is required.")
    if len(business_type) > 100:
        return AccountResult(False, "Business type must be 100 characters or fewer.")
    if len(poc) > 200:
        return AccountResult(False, "Contact person must be 200 characters or fewer.")
    if error := _validate_contact(email, phone_num):
        return AccountResult(False, error)

    acra_result = verify_acra_business(uen=uen, business_name=business_name)
    if not acra_result.verified:
        return AccountResult(False, acra_result.message)

    try:
        user = db.session.get(User, user_id)
        merchant = db.session.get(Merchant, user_id)
        if user is None or merchant is None or user.role != "merchant":
            return AccountResult(False, "Merchant account could not be found.")
        if _email_is_taken_by_another_user(email, user_id):
            return AccountResult(False, "An account with that email address already exists.")

        user.email = email
        user.phone_num = phone_num or None
        merchant.business_name = business_name
        merchant.uen = uen
        merchant.business_type = business_type
        merchant.poc = poc or None
        db.session.commit()
        record_audit_log(
            action="profile.updated",
            entity_type="user",
            actor_id=user_id,
            target_id=user_id,
            entity_id=user_id,
            ip_address=ip_address,
            metadata={"role": "merchant", "result": "success"},
        )
        return AccountResult(True, "Profile updated successfully.")
    except IntegrityError:
        db.session.rollback()
        return AccountResult(False, "Those profile details conflict with another account.")
    except SQLAlchemyError:
        db.session.rollback()
        return AccountResult(False, "Profile update is temporarily unavailable. Please try again.")


def update_admin_profile(
    *,
    user_id: int,
    admin_name: str,
    email: str,
    phone_num: str,
    ip_address: str | None = None,
) -> AccountResult:
    admin_name = _clean(admin_name)
    email = _clean(email).lower()
    phone_num = _clean(phone_num)

    if not admin_name:
        return AccountResult(False, "Administrator name is required.")
    if len(admin_name) > 150:
        return AccountResult(False, "Administrator name must be 150 characters or fewer.")
    if error := _validate_contact(email, phone_num):
        return AccountResult(False, error)

    try:
        user = db.session.get(User, user_id)
        admin = db.session.get(Admin, user_id)
        if user is None or admin is None or user.role != "admin":
            return AccountResult(False, "Administrator account could not be found.")
        if _email_is_taken_by_another_user(email, user_id):
            return AccountResult(False, "An account with that email address already exists.")

        user.email = email
        user.phone_num = phone_num or None
        admin.admin_name = admin_name
        db.session.commit()
        record_audit_log(
            action="profile.updated",
            entity_type="user",
            actor_id=user_id,
            target_id=user_id,
            entity_id=user_id,
            ip_address=ip_address,
            metadata={"role": "admin", "result": "success"},
        )
        return AccountResult(True, "Profile updated successfully.")
    except IntegrityError:
        db.session.rollback()
        return AccountResult(False, "Those profile details conflict with another account.")
    except SQLAlchemyError:
        db.session.rollback()
        return AccountResult(False, "Profile update is temporarily unavailable. Please try again.")


def change_password(
    *,
    user_id: int,
    current_password: str,
    new_password: str,
    confirm_password: str,
    ip_address: str | None = None,
) -> AccountResult:
    if not current_password or not new_password or not confirm_password:
        return AccountResult(False, "Complete all password fields.")
    if len(new_password) < 8:
        return AccountResult(False, "New password must be at least 8 characters long.")
    if len(new_password) > 128:
        return AccountResult(False, "New password must be 128 characters or fewer.")
    if new_password != confirm_password:
        return AccountResult(False, "New passwords do not match.")

    try:
        user = db.session.get(User, user_id)
        if user is None:
            return AccountResult(False, "Account could not be found.")

        # Hash current password and check record
        try:
            current_is_valid = check_password_hash(user.password_hash, current_password)
        except (TypeError, ValueError):
            current_is_valid = False

        if not current_is_valid:
            return AccountResult(False, "Current password is incorrect.")
        if current_password == new_password:
            return AccountResult(False, "New password must be different from your current password.")

        # Hash and store new password
        user.password_hash = bcrypt.hashpw(new_password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")      # Change this first to use new bcrypt hashing algo
        # old: generate_password_hash(new_password)       
        db.session.commit()

        record_audit_log(
            action="password.changed",
            entity_type="user",
            actor_id=user_id,
            target_id=user_id,
            entity_id=user_id,
            ip_address=ip_address,
            metadata={"role": user.role, "result": "success"},
        )
        return AccountResult(True, "Password changed successfully.")
    except SQLAlchemyError:
        db.session.rollback()
        return AccountResult(False, "Password change is temporarily unavailable. Please try again.")
