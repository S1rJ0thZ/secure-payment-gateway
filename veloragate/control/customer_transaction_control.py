"""Read customer-owned payment transactions for the portal."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.exc import SQLAlchemyError

from control.merchant_transaction_control import TRANSACTION_STATUSES
from database import db
from entity.merchant import Merchant
from entity.payment_method import PaymentMethod
from entity.transaction import Transaction


@dataclass(frozen=True)
class CustomerTransactionView:
    transaction_ref: str
    order_reference: str
    merchant_name: str
    amount: Decimal
    currency: str
    status: str
    settlement_status: str
    payment_method: str
    failure_code: str | None
    created_at: datetime


def list_customer_transactions(
    customer_id: int,
    *,
    search: str = "",
    status: str = "",
    limit: int = 200,
) -> list[CustomerTransactionView]:
    """Return only payments assigned to this customer, newest first."""
    search = (search or "").strip()[:128]
    status = (status or "").strip().lower()
    if status not in TRANSACTION_STATUSES:
        status = ""
    limit = max(1, min(int(limit), 200))

    statement = (
        select(Transaction, Merchant.business_name, PaymentMethod.provider_name)
        .join(Merchant, Merchant.user_id == Transaction.merchant_id)
        .outerjoin(PaymentMethod, PaymentMethod.method_id == Transaction.payment_method_id)
        .where(Transaction.customer_id == customer_id)
    )
    if search:
        statement = statement.where(
            or_(
                Transaction.transaction_ref.contains(search, autoescape=True),
                Transaction.order_reference.contains(search, autoescape=True),
                Merchant.business_name.contains(search, autoescape=True),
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
        CustomerTransactionView(
            transaction_ref=transaction.transaction_ref,
            order_reference=transaction.order_reference,
            merchant_name=merchant_name,
            amount=transaction.amount,
            currency=transaction.currency,
            status=transaction.status,
            settlement_status=transaction.settlement_status,
            payment_method=provider_name or "Not selected",
            failure_code=(
                transaction.failure_code
                or transaction.settlement_failure_code
            ),
            created_at=transaction.created_at,
        )
        for transaction, merchant_name, provider_name in rows
    ]
