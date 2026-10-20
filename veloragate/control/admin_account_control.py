"""Read and filter activated user accounts for the administrator portal."""

from dataclasses import dataclass
from datetime import datetime
import re

from sqlalchemy import func, or_, select
from sqlalchemy.exc import SQLAlchemyError

from database import db
from entity.admin import Admin
from entity.customer import Customer
from entity.merchant import Merchant
from entity.user import User


ACCOUNT_ROLES = ("customer", "merchant", "admin")
ACCOUNT_STATUSES = ("active", "suspended")
_ID_SEARCH = re.compile(r"^(?:CUS|MER|ADM)?-?0*(\d+)$", re.IGNORECASE)


@dataclass(frozen=True)
class AdminAccountView:
    user_id: int
    name: str
    email: str
    phone_num: str | None
    role: str
    status: str
    created_at: datetime

    @property
    def account_id(self) -> str:
        prefix = {"customer": "CUS", "merchant": "MER", "admin": "ADM"}[self.role]
        return f"{prefix}-{self.user_id:06d}"


@dataclass(frozen=True)
class AdminAccountStatusResult:
    success: bool
    changed: bool
    message: str
    role: str | None = None
    previous_status: str | None = None
    status: str | None = None


def list_admin_accounts(
    *,
    search: str = "",
    role: str = "",
    status: str = "",
    limit: int = 500,
) -> list[AdminAccountView]:
    """Return activated accounts matching validated administrator filters.

    Inactive rows represent registrations that have not completed activation and
    are deliberately omitted from account management.
    """
    search = (search or "").strip()[:200]
    role = (role or "").strip().lower()
    status = (status or "").strip().lower()
    role = role if role in ACCOUNT_ROLES else ""
    status = status if status in ACCOUNT_STATUSES else ""
    limit = max(1, min(int(limit), 500))

    display_name = func.coalesce(
        Customer.full_name,
        Merchant.business_name,
        Admin.admin_name,
        User.email,
    )
    statement = (
        select(User, display_name.label("display_name"))
        .outerjoin(Customer, Customer.user_id == User.user_id)
        .outerjoin(Merchant, Merchant.user_id == User.user_id)
        .outerjoin(Admin, Admin.user_id == User.user_id)
        .where(User.account_status.in_(ACCOUNT_STATUSES))
    )
    if search:
        criteria = [
            func.lower(User.email).contains(search.lower(), autoescape=True),
            func.lower(display_name).contains(search.lower(), autoescape=True),
        ]
        id_match = _ID_SEARCH.fullmatch(search)
        if id_match:
            criteria.append(User.user_id == int(id_match.group(1)))
        statement = statement.where(or_(*criteria))
    if role:
        statement = statement.where(User.role == role)
    if status:
        statement = statement.where(User.account_status == status)

    statement = statement.order_by(User.created_at.desc(), User.user_id.desc()).limit(limit)
    try:
        rows = db.session.execute(statement).all()
    except SQLAlchemyError:
        db.session.rollback()
        return []

    return [
        AdminAccountView(
            user_id=user.user_id,
            name=name,
            email=user.email,
            phone_num=user.phone_num,
            role=user.role,
            status=user.account_status,
            created_at=user.created_at,
        )
        for user, name in rows
    ]


def set_admin_account_status(
    *,
    user_id: int,
    status: str,
    actor_id: int,
) -> AdminAccountStatusResult:
    """Suspend or reactivate an activated account from the admin portal."""
    requested_status = (status or "").strip().lower()
    if requested_status not in ACCOUNT_STATUSES:
        return AdminAccountStatusResult(
            False, False, "Select either active or suspended."
        )

    try:
        user = db.session.scalar(
            select(User).where(User.user_id == user_id).with_for_update()
        )
        if user is None or user.account_status not in ACCOUNT_STATUSES:
            return AdminAccountStatusResult(
                False, False, "Activated account could not be found."
            )

        previous_status = user.account_status
        if requested_status == previous_status:
            return AdminAccountStatusResult(
                True,
                False,
                f"Account is already {requested_status}.",
                user.role,
                previous_status,
                previous_status,
            )

        if user.user_id == actor_id and requested_status == "suspended":
            return AdminAccountStatusResult(
                False,
                False,
                "You cannot suspend the administrator account you are currently using.",
                user.role,
                previous_status,
                previous_status,
            )

        if user.role == "admin" and requested_status == "suspended":
            active_admin_ids = list(
                db.session.scalars(
                    select(User.user_id)
                    .where(User.role == "admin", User.account_status == "active")
                    .with_for_update()
                )
            )
            if len(active_admin_ids) <= 1:
                return AdminAccountStatusResult(
                    False,
                    False,
                    "The last active administrator cannot be suspended.",
                    user.role,
                    previous_status,
                    previous_status,
                )

        user.account_status = requested_status
        db.session.commit()
        action = "reactivated" if requested_status == "active" else "suspended"
        return AdminAccountStatusResult(
            True,
            True,
            f"Account {action} successfully.",
            user.role,
            previous_status,
            requested_status,
        )
    except SQLAlchemyError:
        db.session.rollback()
        return AdminAccountStatusResult(
            False,
            False,
            "Account status could not be updated. Please try again.",
        )
