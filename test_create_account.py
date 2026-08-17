"""Interactively create a test user in the configured Aiven database."""

from getpass import getpass

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from werkzeug.security import generate_password_hash

from app import app
from database import db


ACCOUNT_STATUSES = {"inactive", "active", "suspended"}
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


def prompt_email() -> str:
    while True:
        email = prompt_required("Email", 255).lower()
        if "@" in email and not email.startswith("@") and not email.endswith("@"):
            return email
        print("Enter a valid email address.")


def prompt_phone() -> str | None:
    while True:
        phone = input("Phone number (optional): ").strip()
        if len(phone) <= 20:
            return phone or None
        print("Phone number must be 20 characters or fewer.")


def prompt_password() -> str:
    while True:
        password = getpass("Password: ")
        if len(password) < 8:
            print("Password must contain at least 8 characters.")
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


def create_account() -> None:
    print("Create a test account\n")

    email = prompt_email()
    phone = prompt_phone()
    password_hash = generate_password_hash(prompt_password())
    account_status = prompt_choice("Account status", ACCOUNT_STATUSES, "inactive")
    role = prompt_choice("Role", USER_ROLES, "customer")

    admin_name = None
    security_level = None
    if role == "admin":
        admin_name = prompt_required("Admin name", 150)
        security_level = prompt_choice("Security level", SECURITY_LEVELS, "1")

    try:
        with app.app_context(), db.engine.begin() as connection:
            result = connection.execute(
                text(
                    """
                    INSERT INTO users
                        (email, phone_num, password_hash, account_status, role)
                    VALUES
                        (:email, :phone_num, :password_hash, :account_status, :role)
                    """
                ),
                {
                    "email": email,
                    "phone_num": phone,
                    "password_hash": password_hash,
                    "account_status": account_status,
                    "role": role,
                },
            )
            user_id = result.lastrowid

            if admin_name is not None:
                connection.execute(
                    text(
                        """
                        INSERT INTO admins (user_id, admin_name, security_level)
                        VALUES (:user_id, :admin_name, :security_level)
                        """
                    ),
                    {
                        "user_id": user_id,
                        "admin_name": admin_name,
                        "security_level": security_level,
                    },
                )
    except IntegrityError:
        raise SystemExit("Account was not created. That email may already exist.")
    except SQLAlchemyError:
        raise SystemExit(
            "Account was not created because of a database error. "
            "Confirm that the users and admins tables exist."
        )

    print(f"Created {role} account successfully with user_id {user_id}.")


if __name__ == "__main__":
    create_account()
