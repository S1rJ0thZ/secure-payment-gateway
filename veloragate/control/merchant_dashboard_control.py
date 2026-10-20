"""Database-backed dashboard and statistics summaries for merchants."""

from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from control.timezone_control import SINGAPORE_TIME_ZONE, utc_to_singapore
from database import db
from entity.transaction import Transaction


FAILED_STATUSES = {"declined", "blocked", "cancelled"}
IN_PROGRESS_STATUSES = {"pending", "requires_otp", "processing", "unknown"}


@dataclass(frozen=True)
class MerchantDashboardView:
    payment_value: Decimal
    total_transactions: int
    successful: int
    failed: int
    flagged: int
    in_progress: int
    success_rate: float
    daily_labels: tuple[str, ...]
    daily_counts: tuple[int, ...]
    daily_values: tuple[float, ...]
    range_label: str

    @property
    def outcome_values(self) -> tuple[int, ...]:
        return self.successful, self.failed, self.flagged, self.in_progress

    def chart_data(self, prefix: str) -> dict[str, dict[str, object]]:
        return {
            f"{prefix}_value": {
                "labels": list(self.daily_labels),
                "values": list(self.daily_values),
            },
            f"{prefix}_volume": {
                "labels": list(self.daily_labels),
                "values": list(self.daily_counts),
            },
            f"{prefix}_outcomes": {
                "labels": ["Successful", "Failed", "Flagged", "In progress"],
                "values": list(self.outcome_values),
            },
        }


def _parse_date_range(value: str) -> tuple[datetime | None, datetime | None]:
    parts = [part.strip() for part in (value or "").split(" to ") if part.strip()]
    if not parts or len(parts) > 2:
        return None, None

    def parse(part: str):
        for date_format in ("%d %b %Y", "%Y-%m-%d"):
            try:
                return datetime.strptime(part, date_format).date()
            except ValueError:
                continue
        return None

    start_day = parse(parts[0])
    end_day = parse(parts[-1])
    if start_day is None or end_day is None or end_day < start_day:
        return None, None
    if (end_day - start_day).days > 365:
        return None, None
    start = datetime.combine(start_day, time.min, SINGAPORE_TIME_ZONE)
    end = datetime.combine(end_day + timedelta(days=1), time.min, SINGAPORE_TIME_ZONE)
    return (
        start.astimezone(UTC).replace(tzinfo=None),
        end.astimezone(UTC).replace(tzinfo=None),
    )


def _default_chart_range(now: datetime) -> tuple[datetime, datetime]:
    current = now if now.tzinfo is not None else now.replace(tzinfo=UTC)
    today = current.astimezone(SINGAPORE_TIME_ZONE).date()
    start = datetime.combine(today - timedelta(days=6), time.min, SINGAPORE_TIME_ZONE)
    end = datetime.combine(today + timedelta(days=1), time.min, SINGAPORE_TIME_ZONE)
    return (
        start.astimezone(UTC).replace(tzinfo=None),
        end.astimezone(UTC).replace(tzinfo=None),
    )


def load_merchant_dashboard(
    merchant_id: int,
    *,
    date_range: str = "",
    now: datetime | None = None,
) -> MerchantDashboardView:
    """Summarise only one merchant's transactions and daily chart activity."""
    selected_start, selected_end = _parse_date_range(date_range)
    chart_start, chart_end = (
        (selected_start, selected_end)
        if selected_start is not None and selected_end is not None
        else _default_chart_range(now or datetime.now(UTC))
    )
    range_label = "Selected range" if selected_start is not None else "Last 7 days"

    statement = (
        select(
            Transaction.status,
            Transaction.amount,
            Transaction.created_at,
        )
        .where(Transaction.merchant_id == merchant_id)
    )
    if selected_start is not None and selected_end is not None:
        statement = statement.where(
            Transaction.created_at >= selected_start,
            Transaction.created_at < selected_end,
        )
    try:
        rows = db.session.execute(statement).all()
    except SQLAlchemyError:
        db.session.rollback()
        rows = []

    start_day = utc_to_singapore(chart_start).date()
    end_day = utc_to_singapore(chart_end - timedelta(microseconds=1)).date()
    day_count = (end_day - start_day).days + 1
    days = [start_day + timedelta(days=offset) for offset in range(day_count)]
    daily_counts = {day: 0 for day in days}
    daily_values = {day: Decimal("0") for day in days}
    successful = failed = flagged = in_progress = 0
    payment_value = Decimal("0")

    for status, amount, created_at in rows:
        if status == "flagged":
            flagged += 1
        elif status == "approved":
            successful += 1
            payment_value += amount
        elif status in FAILED_STATUSES:
            failed += 1
        elif status in IN_PROGRESS_STATUSES:
            in_progress += 1

        if chart_start <= created_at < chart_end:
            local_day = utc_to_singapore(created_at).date()
            if local_day in daily_counts:
                daily_counts[local_day] += 1
                if status == "approved":
                    daily_values[local_day] += amount

    total = len(rows)
    return MerchantDashboardView(
        payment_value=payment_value,
        total_transactions=total,
        successful=successful,
        failed=failed,
        flagged=flagged,
        in_progress=in_progress,
        success_rate=(successful / total * 100) if total else 0.0,
        daily_labels=tuple(day.strftime("%d %b") for day in days),
        daily_counts=tuple(daily_counts[day] for day in days),
        daily_values=tuple(float(daily_values[day]) for day in days),
        range_label=range_label,
    )
