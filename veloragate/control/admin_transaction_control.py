"""Read and filter gateway-wide transactions for the administrator portal."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from sqlalchemy import func, or_, select
from sqlalchemy.exc import SQLAlchemyError

from database import db
from entity.customer import Customer
from entity.fraud_assessment import FraudAssessment
from entity.merchant import Merchant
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
FRAUD_DECISIONS = ("allow", "otp", "review")
BANK_SERVICES = ("BANKA", "BANKB", "BANKC")


@dataclass(frozen=True)
class AdminTransactionView:
    transaction_ref: str
    order_reference: str
    customer_name: str
    merchant_name: str
    amount: Decimal
    currency: str
    status: str
    settlement_status: str
    payment_method: str
    bank_code: str
    bank_authorisation_ref: str | None
    settlement_ref: str | None
    failure_code: str | None
    risk_score: float | None
    risk_decision: str | None
    created_at: datetime

    @property
    def created_at_singapore(self) -> datetime:
        return utc_to_singapore(self.created_at)


def _parse_amount(value: str) -> Decimal | None:
    try:
        amount = Decimal((value or "").replace(",", "").strip())
    except InvalidOperation:
        return None
    return amount if amount >= 0 else None


def _parse_date_range(value: str) -> tuple[datetime | None, datetime | None]:
    """Parse the Flatpickr range and return an inclusive start/exclusive end."""
    parts = [part.strip() for part in (value or "").split(" to ") if part.strip()]
    if not parts:
        return None, None

    def parse(part: str) -> datetime | None:
        for date_format in ("%d %b %Y", "%Y-%m-%d"):
            try:
                return datetime.strptime(part, date_format)
            except ValueError:
                continue
        return None

    start = parse(parts[0])
    end_date = parse(parts[-1]) if len(parts) > 1 else start
    return start, end_date + timedelta(days=1) if end_date else None


def list_admin_transactions(
    *,
    search: str = "",
    status: str = "",
    fraud_decision: str = "",
    service: str = "",
    date_range: str = "",
    min_amount: str = "",
    max_amount: str = "",
    limit: int = 500,
) -> list[AdminTransactionView]:
    """Return gateway transactions matching validated administrator filters."""
    search = (search or "").strip()[:200]
    status = (status or "").strip().lower()
    fraud_decision = (fraud_decision or "").strip().lower()
    service = (service or "").strip().upper()
    status = status if status in TRANSACTION_STATUSES else ""
    fraud_decision = fraud_decision if fraud_decision in FRAUD_DECISIONS else ""
    service = service if service in (*BANK_SERVICES, "UNROUTED") else ""
    minimum = _parse_amount(min_amount)
    maximum = _parse_amount(max_amount)
    start, end = _parse_date_range(date_range)
    limit = max(1, min(int(limit), 500))

    latest_assessment = (
        select(
            FraudAssessment.transaction_ref.label("transaction_ref"),
            func.max(FraudAssessment.assessment_id).label("assessment_id"),
        )
        .group_by(FraudAssessment.transaction_ref)
        .subquery()
    )
    statement = (
        select(
            Transaction,
            Customer.full_name,
            Merchant.business_name,
            PaymentMethod.provider_name,
            FraudAssessment.risk_score,
            FraudAssessment.decision,
        )
        .join(Merchant, Merchant.user_id == Transaction.merchant_id)
        .outerjoin(Customer, Customer.user_id == Transaction.customer_id)
        .outerjoin(PaymentMethod, PaymentMethod.method_id == Transaction.payment_method_id)
        .outerjoin(
            latest_assessment,
            latest_assessment.c.transaction_ref == Transaction.transaction_ref,
        )
        .outerjoin(
            FraudAssessment,
            FraudAssessment.assessment_id == latest_assessment.c.assessment_id,
        )
    )
    if search:
        statement = statement.where(
            or_(
                Transaction.transaction_ref.contains(search, autoescape=True),
                Transaction.order_reference.contains(search, autoescape=True),
                Customer.full_name.contains(search, autoescape=True),
                Merchant.business_name.contains(search, autoescape=True),
            )
        )
    if status:
        statement = statement.where(Transaction.status == status)
    if fraud_decision:
        statement = statement.where(FraudAssessment.decision == fraud_decision)
    if service == "UNROUTED":
        statement = statement.where(Transaction.bank_authorisation_ref.is_(None))
    elif service:
        statement = statement.where(
            Transaction.bank_authorisation_ref.startswith(f"{service}:", autoescape=True)
        )
    if start:
        statement = statement.where(Transaction.created_at >= start)
    if end:
        statement = statement.where(Transaction.created_at < end)
    if minimum is not None:
        statement = statement.where(Transaction.amount >= minimum)
    if maximum is not None:
        statement = statement.where(Transaction.amount <= maximum)

    statement = statement.order_by(
        Transaction.created_at.desc(), Transaction.transaction_ref.desc()
    ).limit(limit)
    try:
        rows = db.session.execute(statement).all()
    except SQLAlchemyError:
        db.session.rollback()
        return []

    results = []
    for transaction, customer, merchant, provider, risk_score, decision in rows:
        bank_ref = transaction.bank_authorisation_ref
        bank_code = bank_ref.split(":", 1)[0] if bank_ref and ":" in bank_ref else ""
        results.append(
            AdminTransactionView(
                transaction_ref=transaction.transaction_ref,
                order_reference=transaction.order_reference,
                customer_name=customer or "Awaiting customer",
                merchant_name=merchant,
                amount=transaction.amount,
                currency=transaction.currency,
                status=transaction.status,
                settlement_status=transaction.settlement_status,
                payment_method=provider or "Not selected",
                bank_code=bank_code,
                bank_authorisation_ref=bank_ref,
                settlement_ref=transaction.settlement_ref,
                failure_code=transaction.failure_code or transaction.settlement_failure_code,
                risk_score=risk_score,
                risk_decision=decision,
                created_at=transaction.created_at,
            )
        )
    return results
