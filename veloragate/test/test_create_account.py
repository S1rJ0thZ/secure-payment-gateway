"""Interactively create and email-verify a test account."""

import sys
from datetime import date
from getpass import getpass
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from werkzeug.security import generate_password_hash

from app import app
from control.otp_control import create_otp
from control.registration_control import verify_registration_otp
from database import db
from entity.admin import Admin
from entity.customer import Customer
from entity.merchant import Merchant
from entity.user import User


SECURITY_LEVELS = {"1", "2", "3"}
USER_ROLES = {"customer", "merchant", "admin"}


def prompt_required(label: str, max_length: int) -> str:
    while True:
        value = input(f"{label}: ").strip()
        if not value:
            print(f"{label} is required.")
        elif len(value) > max_length:
            print(f"{label} must be {max_length} characters or fewer.")
        else:
            return value


def prompt_optional(label: str, max_length: int) -> str | None:
    while True:
        value = input(f"{label} (optional): ").strip()
        if len(value) <= max_length:
            return value or None
        print(f"{label} must be {max_length} characters or fewer.")


def prompt_email() -> str:
    while True:
        email = prompt_required("Email", 255).lower()
        if "@" in email and not email.startswith("@") and not email.endswith("@"):
            return email
        print("Enter a valid email address.")


def prompt_password() -> str:
    while True:
        password = getpass("Password: ")
        if len(password) < 8:
            print("Password must contain at least 8 characters.")
            continue
        if len(password) > 128:
            print("Password must contain no more than 128 characters.")
            continue
        if password != getpass("Confirm password: "):
            print("Passwords do not match.")
            continue
        return password


def prompt_choice(label: str, choices: set[str], default: str) -> str:
    choices_display = "/".join(sorted(choices))
    while True:
        value = input(f"{label} ({choices_display}) [{default}]: ").strip().lower()
        value = value or default
        if value in choices:
            return value
        print(f"Choose one of: {choices_display}.")


def prompt_adult_birth_date() -> date:
    while True:
        raw_value = input("Date of birth (YYYY-MM-DD): ").strip()
        try:
            birth_date = date.fromisoformat(raw_value)
        except ValueError:
            print("Enter a valid date in YYYY-MM-DD format.")
            continue
        today = date.today()
        age = today.year - birth_date.year - (
            (today.month, today.day) < (birth_date.month, birth_date.day)
        )
        if 18 <= age <= 120:
            return birth_date
        print("Customer age must be between 18 and 120.")


def prompt_profile(role: str) -> dict[str, object]:
    if role == "customer":
        return {
            "full_name": prompt_required("Full name", 150),
            "date_of_birth": prompt_adult_birth_date(),
        }

    if role == "merchant":
        return {
            "uen": prompt_required("UEN", 100).upper(),
            "business_name": prompt_required("Business name", 200),
            "business_type": prompt_required("Business type", 100),
        }

    return {
        "admin_name": prompt_required("Admin name", 150),
        "security_level": prompt_choice("Security level", SECURITY_LEVELS, "1"),
    }


def build_profile(role: str, user_id: int, details: dict[str, object]):
    profile_types = {
        "customer": Customer,
        "merchant": Merchant,
        "admin": Admin,
    }
    return profile_types[role](user_id=user_id, **details)


def create_inactive_account() -> tuple[int, str, str]:
    print("Create a test account\n")

    email = prompt_email()
    phone = prompt_optional("Phone number", 20)
    password_hash = generate_password_hash(prompt_password())
    role = prompt_choice("Role", USER_ROLES, "customer")
    profile_details = prompt_profile(role)

    try:
        user = User(
            email=email,
            phone_num=phone,
            password_hash=password_hash,
            account_status="inactive",
            role=role,
        )
        db.session.add(user)
        db.session.flush()
        db.session.add(build_profile(role, user.user_id, profile_details))
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise SystemExit("Account was not created. That email may already exist.")
    except SQLAlchemyError:
        db.session.rollback()
        raise SystemExit(
            "Account was not created because of a database error. "
            "Confirm that the users, role profile, and otp tables exist."
        )

    print(
        f"Created {role} user {user.user_id} with account_status='inactive'."
    )
    return user.user_id, email, role


def activate_after_correct_otp(user_id: int) -> bool:
    for attempt_number in range(1, 4):
        entered_otp = input("Enter the 6-digit OTP sent to your email: ").strip()
        if len(entered_otp) != 6 or not entered_otp.isdigit():
            print("The OTP must contain exactly 6 digits.")
            continue

        result = verify_registration_otp(user_id=user_id, otp=entered_otp)
        if result.success:
            print(result.message)
            return True

        attempts_left = 3 - attempt_number
        if attempts_left:
            print(f"{result.message} {attempts_left} input attempt(s) remain.")

    print("OTP verification failed. The account remains inactive.")
    return False


def create_account() -> None:
    with app.app_context():
        user_id, email, _role = create_inactive_account()
        otp_created, message = create_otp(user_id)
        if not otp_created:
            print(f"OTP could not be issued: {message}")
            print("The account remains inactive.")
            return

        print(f"{message}. Check {email} for the verification code.")
        activate_after_correct_otp(user_id)


if __name__ == "__main__":
    create_account()
