"""Database-backed summary for the customer dashboard."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from control.timezone_control import SINGAPORE_TIME_ZONE, utc_to_singapore
from database import db
from entity.transaction import Transaction


IN_PROGRESS_STATUSES = {"pending", "requires_otp", "processing", "unknown"}


@dataclass(frozen=True)
class CustomerDashboardView:
    total_payments: int
    successful: int
    pending: int
    flagged: int
    successful_value: Decimal
    daily_labels: tuple[str, ...]
    daily_values: tuple[int, ...]

    @property
    def chart_data(self) -> dict[str, dict[str, list[str] | list[int]]]:
        return {
            "customer_activity": {
                "labels": list(self.daily_labels),
                "values": list(self.daily_values),
            }
        }


def _seven_day_window(now: datetime) -> tuple[list, datetime]:
    current = now if now.tzinfo is not None else now.replace(tzinfo=UTC)
    today = current.astimezone(SINGAPORE_TIME_ZONE).date()
    days = [today - timedelta(days=offset) for offset in range(6, -1, -1)]
    start_singapore = datetime.combine(days[0], datetime.min.time(), SINGAPORE_TIME_ZONE)
    return days, start_singapore.astimezone(UTC).replace(tzinfo=None)


def load_customer_dashboard(
    customer_id: int, *, now: datetime | None = None
) -> CustomerDashboardView:
    """Summarise only the authenticated customer's payment activity."""
    days, chart_start = _seven_day_window(now or datetime.now(UTC))
    statement = (
        select(
            Transaction.status,
            Transaction.amount,
            Transaction.created_at,
        )
        .where(Transaction.customer_id == customer_id)
    )
    try:
        rows = db.session.execute(statement).all()
    except SQLAlchemyError:
        db.session.rollback()
        rows = []

    daily_counts = {day: 0 for day in days}
    successful = pending = flagged = 0
    successful_value = Decimal("0")
    for status, amount, created_at in rows:
        if status == "flagged":
            flagged += 1
        elif status == "approved":
            successful += 1
            successful_value += amount
        elif status in IN_PROGRESS_STATUSES:
            pending += 1
        if created_at >= chart_start:
            local_day = utc_to_singapore(created_at).date()
            if local_day in daily_counts:
                daily_counts[local_day] += 1

    return CustomerDashboardView(
        total_payments=len(rows),
        successful=successful,
        pending=pending,
        flagged=flagged,
        successful_value=successful_value,
        daily_labels=tuple(day.strftime("%d %b") for day in days),
        daily_values=tuple(daily_counts[day] for day in days),
    )
