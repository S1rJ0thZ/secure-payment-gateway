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
