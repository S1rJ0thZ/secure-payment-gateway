"""Read merchant-owned payment transactions for the portal."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.exc import SQLAlchemyError

from database import db
from entity.customer import Customer
from entity.payment_method import PaymentMethod
from entity.transaction import Transaction
from control.timezone_control import utc_to_singapore


TRANSACTION_STATUSES = (
    "pending",
    "requires_otp",
    "processing",
    "approved",
    "declined",
    "blocked",
    "flagged",
    "unknown",
    "cancelled",
)


@dataclass(frozen=True)
class MerchantTransactionView:
    transaction_ref: str
    order_reference: str
    customer_name: str
    amount: Decimal
    currency: str
    status: str
    settlement_status: str
    payment_method: str
    bank_authorisation_ref: str | None
    failure_code: str | None
    settlement_ref: str | None
    settlement_failure_code: str | None
    created_at: datetime

    @property
    def created_at_singapore(self) -> datetime:
        return utc_to_singapore(self.created_at)


def list_merchant_transactions(
    merchant_id: int,
    *,
    search: str = "",
    status: str = "",
    limit: int = 200,
) -> list[MerchantTransactionView]:
    """Return only this merchant's transactions, newest first."""
    search = (search or "").strip()[:128]
    status = (status or "").strip().lower()
    if status not in TRANSACTION_STATUSES:
        status = ""
    limit = max(1, min(int(limit), 200))

    statement = (
        select(Transaction, Customer.full_name, PaymentMethod.provider_name)
        .outerjoin(Customer, Customer.user_id == Transaction.customer_id)
        .outerjoin(PaymentMethod, PaymentMethod.method_id == Transaction.payment_method_id)
        .where(Transaction.merchant_id == merchant_id)
    )
    if search:
        statement = statement.where(
            or_(
                Transaction.transaction_ref.contains(search, autoescape=True),
                Transaction.order_reference.contains(search, autoescape=True),
                Customer.full_name.contains(search, autoescape=True),
            )
        )
    if status:
        statement = statement.where(Transaction.status == status)
    statement = statement.order_by(
        Transaction.created_at.desc(), Transaction.transaction_ref.desc()
    ).limit(limit)

    try:
        rows = db.session.execute(statement).all()
    except SQLAlchemyError:
        db.session.rollback()
        return []

    return [
        MerchantTransactionView(
            transaction_ref=transaction.transaction_ref,
            order_reference=transaction.order_reference,
            customer_name=customer_name or "Awaiting customer",
            amount=transaction.amount,
            currency=transaction.currency,
            status=transaction.status,
            settlement_status=transaction.settlement_status,
            payment_method=provider_name or "Not selected",
            bank_authorisation_ref=transaction.bank_authorisation_ref,
            failure_code=transaction.failure_code,
            settlement_ref=transaction.settlement_ref,
            settlement_failure_code=transaction.settlement_failure_code,
            created_at=transaction.created_at,
        )
        for transaction, customer_name, provider_name in rows
    ]
