import re
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from bcrypt import hashpw, gensalt   # Use slower hash to slow down offline dictionary attacks
'''
from werkzeug.security import generate_password_hash
'''

from control.acra_control import verify_acra_business
from control.audit_log_control import record_audit_log
from control.merchant_category_control import is_valid_merchant_business_type
from control.otp_control import validate_otp
from database import db
from entity.customer import Customer
from entity.merchant import Merchant
from entity.user import User


_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@dataclass(frozen=True)
class RegistrationResult:
    success: bool
    message: str
    user: User | None = None


def verify_registration_otp(
    *, user_id: int, otp: str, ip_address: str | None = None
) -> RegistrationResult:
    """Activate an inactive account after generic OTP validation succeeds."""
    try:
        if not validate_otp(user_id, otp, commit=False):
            # Persist a failed attempt or expiry update made by the OTP service.
            db.session.commit()
            return RegistrationResult(False, "The OTP is incorrect, expired, or inactive.")

        user = db.session.get(User, user_id)
        if user is None or user.account_status != "inactive":
            db.session.rollback()
            return RegistrationResult(False, "The inactive account could not be found.")

        user.account_status = "active"
        db.session.commit()
        record_audit_log(
            action="account.activated",
            entity_type="user",
            actor_id=user.user_id,
            target_id=user.user_id,
            entity_id=user.user_id,
            ip_address=ip_address,
            metadata={"role": user.role, "result": "success"},
        )
        return RegistrationResult(True, "Email verified. Your account is now active.", user)
    except SQLAlchemyError:
        db.session.rollback()
        return RegistrationResult(
            False, "Account verification is temporarily unavailable. Please try again."
        )


def _clean(value: str | None) -> str:
    return (value or "").strip()


def _validate_common(
    *, email: str, phone_num: str, password: str, confirm_password: str
) -> str | None:
    if not email:
        return "Email address is required."
    if len(email) > 255 or not _EMAIL_RE.fullmatch(email):
        return "Enter a valid email address."
    if len(phone_num) > 20:
        return "Phone number must be 20 characters or fewer."
    if len(password) < 8:
        return "Password must be at least 8 characters long."
    if len(password) > 128:
        return "Password must be 128 characters or fewer."
    if password != confirm_password:
        return "Passwords do not match."
    return None


def _email_is_taken(email: str) -> bool:
    return (
        db.session.execute(select(User.user_id).where(User.email == email)).scalar_one_or_none()
        is not None
    )


def register_customer(
    *,
    full_name: str,
    birth_date: str,
    email: str,
    phone_num: str,
    password: str,
    confirm_password: str,
    accepted_terms: bool,
    ip_address: str | None = None,
) -> RegistrationResult:
    """Create the users + customers rows in one database transaction."""
    full_name = _clean(full_name)
    birth_date = _clean(birth_date)
    email = _clean(email).lower()
    phone_num = _clean(phone_num)

    common_error = _validate_common(
        email=email,
        phone_num=phone_num,
        password=password,
        confirm_password=confirm_password,
    )
    if common_error:
        return RegistrationResult(False, common_error)
    if not full_name:
        return RegistrationResult(False, "Full name is required.")
    if len(full_name) > 150:
        return RegistrationResult(False, "Full name must be 150 characters or fewer.")
    if not birth_date:
        return RegistrationResult(False, "Date of birth is required.")
    try:
        parsed_birth_date = date.fromisoformat(birth_date)
    except ValueError:
        return RegistrationResult(False, "Enter a valid date of birth.")
    today = date.today()
    age = today.year - parsed_birth_date.year - (
        (today.month, today.day) < (parsed_birth_date.month, parsed_birth_date.day)
    )
    if parsed_birth_date > today or age < 18:
        return RegistrationResult(False, "You must be at least 18 years old to register.")
    if age > 120:
        return RegistrationResult(False, "Enter a valid date of birth.")
    if not accepted_terms:
        return RegistrationResult(False, "You must accept the Terms of Service and Privacy Notice.")

    try:
        if _email_is_taken(email):
            return RegistrationResult(False, "An account with that email address already exists.")

        user = User(
            email=email,
            phone_num=phone_num or None,
            password_hash=hashpw(password.encode("utf-8"), gensalt()).decode("utf-8"),      # Old wekzeug hash generation: generate_password_hash(password)
            account_status="inactive",
            role="customer",
        )
        db.session.add(user)
        db.session.flush()
        db.session.add(
            Customer(
                user_id=user.user_id,
                full_name=full_name,
                date_of_birth=parsed_birth_date,
            )
        )
        db.session.commit()
        record_audit_log(
            action="account.registered",
            entity_type="user",
            target_id=user.user_id,
            entity_id=user.user_id,
            ip_address=ip_address,
            metadata={"role": "customer", "result": "success"},
        )
        return RegistrationResult(
            True,
            "Customer account created. Verify the emailed OTP to activate it.",
            user,
        )
    except IntegrityError:
        db.session.rollback()
        return RegistrationResult(False, "An account with those details already exists.")
    except SQLAlchemyError:
        db.session.rollback()
        return RegistrationResult(False, "Registration is temporarily unavailable. Please try again.")


def register_merchant(
    *,
    business_name: str,
    uen: str,
    business_type: str,
    email: str,
    phone_num: str,
    password: str,
    confirm_password: str,
    ip_address: str | None = None,
) -> RegistrationResult:
    """Create the users + merchants rows in one database transaction."""
    business_name = _clean(business_name)
    uen = _clean(uen).upper()
    business_type = _clean(business_type)
    email = _clean(email).lower()
    phone_num = _clean(phone_num)

    common_error = _validate_common(
        email=email,
        phone_num=phone_num,
        password=password,
        confirm_password=confirm_password,
    )
    if common_error:
        return RegistrationResult(False, common_error)
    if not business_name:
        return RegistrationResult(False, "Business name is required.")
    if len(business_name) > 200:
        return RegistrationResult(False, "Business name must be 200 characters or fewer.")
    if not uen:
        return RegistrationResult(False, "UEN is required.")
    if len(uen) > 100:
        return RegistrationResult(False, "UEN must be 100 characters or fewer.")
    if not business_type:
        return RegistrationResult(False, "Business type is required.")
    if not is_valid_merchant_business_type(business_type):
        return RegistrationResult(False, "Select a valid business type.")
    acra_result = verify_acra_business(uen=uen, business_name=business_name)
    if not acra_result.verified:
        return RegistrationResult(False, acra_result.message)

    try:
        if _email_is_taken(email):
            return RegistrationResult(False, "An account with that email address already exists.")

        user = User(
            email=email,
            phone_num=phone_num or None,
            password_hash=hashpw(password.encode("utf-8"), gensalt()).decode("utf-8"),      # Old werkzeug hash generation: generate_password_hash(password)
            account_status="inactive",
            role="merchant",
        )
        db.session.add(user)
        db.session.flush()
        db.session.add(
            Merchant(
                user_id=user.user_id,
                uen=uen,
                business_name=business_name,
                business_type=business_type,
            )
        )
        db.session.commit()
        record_audit_log(
            action="account.registered",
            entity_type="user",
            target_id=user.user_id,
            entity_id=user.user_id,
            ip_address=ip_address,
            metadata={"role": "merchant", "result": "success"},
        )
        return RegistrationResult(
            True,
            "Merchant account created. Verify the emailed OTP to activate it.",
            user,
        )
    except IntegrityError:
        db.session.rollback()
        return RegistrationResult(False, "An account with those details already exists.")
    except SQLAlchemyError:
        db.session.rollback()
        return RegistrationResult(False, "Registration is temporarily unavailable. Please try again.")
