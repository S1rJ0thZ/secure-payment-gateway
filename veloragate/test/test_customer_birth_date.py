"""Exercise customer birth-date validation and age derivation."""

import os
import sys
from datetime import date
from pathlib import Path


os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ.setdefault("SECRET_KEY", "customer-birth-date-test-secret")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import app  # noqa: E402
from control.registration_control import register_customer  # noqa: E402
from database import db  # noqa: E402
from entity.customer import Customer  # noqa: E402


def _years_ago(years: int) -> date:
    today = date.today()
    try:
        return today.replace(year=today.year - years)
    except ValueError:
        return today.replace(year=today.year - years, day=28)


def main() -> None:
    app.config.update(TESTING=True)
    with app.app_context():
        db.create_all()

        underage = register_customer(
            full_name="Underage Customer",
            birth_date=_years_ago(17).isoformat(),
            email="underage@example.test",
            phone_num="",
            password="Correct-horse-battery-staple1!",
            confirm_password="Correct-horse-battery-staple1!",
            accepted_terms=True,
        )
        assert not underage.success
        assert "at least 18" in underage.message

        birth_date = date(1990, 4, 12)
        adult = register_customer(
            full_name="Adult Customer",
            birth_date=birth_date.isoformat(),
            email="adult@example.test",
            phone_num="",
            password="Correct-horse-battery-staple1!",
            confirm_password="Correct-horse-battery-staple1!",
            accepted_terms=True,
        )
        assert adult.success, adult.message
        customer = db.session.get(Customer, adult.user.user_id)
        assert customer is not None
        assert customer.date_of_birth == birth_date
        expected_age = date.today().year - 1990 - (
            (date.today().month, date.today().day) < (4, 12)
        )
        assert customer.age_on() == expected_age

        page = app.test_client().get("/register/customer")
        assert page.status_code == 200
        assert b'name="birth_date"' in page.data
        assert b'autocomplete="bday"' in page.data
        print("customer birth-date registration passed")


if __name__ == "__main__":
    main()
