"""Database-backed operational reports for the administrator portal."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from control.admin_service_control import APPROVED_BANKS
from control.timezone_control import SINGAPORE_TIME_ZONE, utc_to_singapore
from database import db
from entity.merchant import Merchant
from entity.transaction import Transaction
from entity.user import User


REPORT_TYPES = {
    "transactional": "Transactional & Financial Report",
    "success": "Payment Success Rate",
    "fraud": "Fraud Activity Summary",
}
REPORT_TYPE_ALIASES = {
    "operational": "transactional",
    "financial": "transactional",
    "volume": "transactional",
}
REPORT_STATUSES = {
    "successful": "Successful",
    "failed": "Failed",
    "flagged": "Flagged",
    "in_progress": "In progress",
}
FAILED_STATUSES = {"declined", "blocked", "cancelled"}
IN_PROGRESS_STATUSES = {"pending", "requires_otp", "processing", "unknown"}


@dataclass(frozen=True)
class ReportMerchantView:
    user_id: int
    business_name: str


@dataclass(frozen=True)
class ReportMetricView:
    label: str
    value: str
    display: str
    prefix: str = ""
    suffix: str = ""
    decimals: int = 0


@dataclass(frozen=True)
class AdminReportView:
    title: str
    range_label: str
    total_value: Decimal
    total_volume: int
    successful: int
    failed: int
    flagged: int
    in_progress: int
    success_rate: float
    failure_rate: float
    primary_chart_title: str
    primary_chart_label: str
    daily_labels: tuple[str, ...]
    daily_values: tuple[int | float, ...]
    outcome_values: tuple[int, ...]
    metrics: tuple[ReportMetricView, ...]
    secondary_chart_title: str
    secondary_chart_summary: str
    secondary_chart_type: str
    secondary_chart_label: str
    secondary_chart_labels: tuple[str, ...]
    secondary_chart_values: tuple[int | float, ...]

    @property
    def chart_data(self) -> dict[str, dict[str, object]]:
        return {
            "admin_report_primary": {
                "labels": list(self.daily_labels),
                "values": list(self.daily_values),
            },
            "admin_report_secondary": {
                "labels": list(self.secondary_chart_labels),
                "values": list(self.secondary_chart_values),
            },
        }


def list_report_merchants() -> tuple[ReportMerchantView, ...]:
    try:
        rows = db.session.execute(
            select(Merchant.user_id, Merchant.business_name)
            .join(User, User.user_id == Merchant.user_id)
            .where(User.account_status == "active")
            .order_by(Merchant.business_name.asc(), Merchant.user_id.asc())
        ).all()
    except SQLAlchemyError:
        db.session.rollback()
        return ()
    return tuple(ReportMerchantView(int(user_id), name) for user_id, name in rows)


def _parse_date(part: str) -> date | None:
    for date_format in ("%d %b %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(part, date_format).date()
        except ValueError:
            continue
    return None


def _report_range(value: str, now: datetime) -> tuple[datetime, datetime, str]:
    parts = [part.strip() for part in (value or "").split(" to ") if part.strip()]
    start_day = _parse_date(parts[0]) if parts else None
    end_day = _parse_date(parts[-1]) if parts and len(parts) <= 2 else None
    if (
        start_day is None
        or end_day is None
        or end_day < start_day
        or (end_day - start_day).days > 365
    ):
        current = now if now.tzinfo is not None else now.replace(tzinfo=UTC)
        end_day = current.astimezone(SINGAPORE_TIME_ZONE).date()
        start_day = end_day - timedelta(days=29)
        label = "Last 30 days"
    else:
        label = (
            start_day.strftime("%d %b %Y")
            if start_day == end_day
            else f"{start_day:%d %b %Y} – {end_day:%d %b %Y}"
        )
    start = datetime.combine(start_day, time.min, SINGAPORE_TIME_ZONE)
    end = datetime.combine(end_day + timedelta(days=1), time.min, SINGAPORE_TIME_ZONE)
    return (
        start.astimezone(UTC).replace(tzinfo=None),
        end.astimezone(UTC).replace(tzinfo=None),
        label,
    )


def _matches_status(status: str, status_filter: str) -> bool:
    if not status_filter:
        return True
    if status_filter == "successful":
        return status == "approved"
    if status_filter == "failed":
        return status in FAILED_STATUSES
    if status_filter == "flagged":
        return status == "flagged"
    return status in IN_PROGRESS_STATUSES


def normalize_report_type(value: str) -> str:
    normalized = REPORT_TYPE_ALIASES.get(value, value)
    return normalized if normalized in REPORT_TYPES else "transactional"


def load_admin_report(
    *,
    report_type: str = "transactional",
    date_range: str = "",
    merchant_id: str = "",
    bank: str = "",
    status_filter: str = "",
    now: datetime | None = None,
) -> AdminReportView:
    """Build a filtered report from gateway transaction records."""
    report_type = normalize_report_type(report_type)
    status_filter = status_filter if status_filter in REPORT_STATUSES else ""
    bank = bank.upper() if bank else ""
    valid_banks = {item.code for item in APPROVED_BANKS}
    bank = bank if bank in valid_banks or bank == "UNROUTED" else ""
    try:
        selected_merchant_id = int(merchant_id) if merchant_id else None
    except (TypeError, ValueError):
        selected_merchant_id = None

    start, end, range_label = _report_range(date_range, now or datetime.now(UTC))
    statement = select(
        Transaction.status,
        Transaction.amount,
        Transaction.created_at,
        Transaction.bank_authorisation_ref,
    ).where(Transaction.created_at >= start, Transaction.created_at < end)
    if selected_merchant_id is not None:
        statement = statement.where(Transaction.merchant_id == selected_merchant_id)
    if bank == "UNROUTED":
        statement = statement.where(Transaction.bank_authorisation_ref.is_(None))
    elif bank:
        statement = statement.where(
            Transaction.bank_authorisation_ref.startswith(f"{bank}:", autoescape=True)
        )

    try:
        rows = db.session.execute(statement).all()
    except SQLAlchemyError:
        db.session.rollback()
        rows = []

    rows = [row for row in rows if _matches_status(row.status, status_filter)]
    start_day = utc_to_singapore(start).date()
    end_day = utc_to_singapore(end - timedelta(microseconds=1)).date()
    days = [
        start_day + timedelta(days=offset)
        for offset in range((end_day - start_day).days + 1)
    ]
    daily_counts = {day: 0 for day in days}
    daily_value = {day: Decimal("0") for day in days}
    daily_success = {day: 0 for day in days}
    daily_fraud_affected = {day: 0 for day in days}
    successful = failed = flagged = in_progress = 0
    blocked = 0
    total_value = Decimal("0")
    at_risk_value = Decimal("0")

    for status, amount, created_at, _bank_ref in rows:
        local_day = utc_to_singapore(created_at).date()
        if local_day in daily_counts:
            daily_counts[local_day] += 1
        if status == "approved":
            successful += 1
            total_value += amount
            if local_day in daily_value:
                daily_value[local_day] += amount
                daily_success[local_day] += 1
        elif status in FAILED_STATUSES:
            failed += 1
            if status == "blocked":
                blocked += 1
                at_risk_value += amount
                if local_day in daily_fraud_affected:
                    daily_fraud_affected[local_day] += 1
        elif status == "flagged":
            flagged += 1
            at_risk_value += amount
            if local_day in daily_fraud_affected:
                daily_fraud_affected[local_day] += 1
        else:
            in_progress += 1

    total_volume = len(rows)
    success_rate = (successful / total_volume * 100) if total_volume else 0.0
    failure_rate = (failed / total_volume * 100) if total_volume else 0.0
    fraud_affected = flagged + blocked
    fraud_affected_rate = (
        fraud_affected / total_volume * 100 if total_volume else 0.0
    )
    average_approved_value = (
        total_value / successful if successful else Decimal("0")
    )

    if report_type == "transactional":
        primary_title = "Approved Payment Value by Day"
        primary_label = "Approved value (SGD)"
        primary_values = tuple(float(daily_value[day]) for day in days)
        metrics = (
            ReportMetricView("Approved Value", str(total_value), f"SGD {total_value:.2f}", "SGD ", decimals=2),
            ReportMetricView("Transaction Volume", str(total_volume), str(total_volume)),
            ReportMetricView("Approved Payments", str(successful), str(successful)),
            ReportMetricView("Average Approved Value", str(average_approved_value), f"SGD {average_approved_value:.2f}", "SGD ", decimals=2),
        )
        secondary_title = "Transaction Volume by Day"
        secondary_summary = (
            f"{total_volume} payment requests across {len(days)} days"
        )
        secondary_type = "bar"
        secondary_label = "Transactions"
        secondary_labels = tuple(day.strftime("%d %b") for day in days)
        secondary_values = tuple(daily_counts[day] for day in days)
    elif report_type == "success":
        primary_title = "Payment Success Rate by Day"
        primary_label = "Success rate (%)"
        primary_values = tuple(
            (daily_success[day] / daily_counts[day] * 100)
            if daily_counts[day]
            else 0.0
            for day in days
        )
        other_outcomes = total_volume - successful - failed
        metrics = (
            ReportMetricView("Successful Payments", str(successful), str(successful)),
            ReportMetricView("Failed Payments", str(failed), str(failed)),
            ReportMetricView("Success Rate", str(success_rate), f"{success_rate:.1f}%", suffix="%", decimals=1),
            ReportMetricView("Failure Rate", str(failure_rate), f"{failure_rate:.1f}%", suffix="%", decimals=1),
        )
        secondary_title = "Success vs Failure"
        secondary_summary = (
            f"{successful} successful · {failed} failed · "
            f"{other_outcomes} pending or flagged"
        )
        secondary_labels = ("Successful", "Failed", "Other")
        secondary_values = (successful, failed, other_outcomes)
        secondary_type = "doughnut"
        secondary_label = "Payments"
    elif report_type == "fraud":
        primary_title = "Fraud-Affected Payments by Day"
        primary_label = "Flagged or blocked payments"
        primary_values = tuple(daily_fraud_affected[day] for day in days)
        other_outcomes = total_volume - fraud_affected
        metrics = (
            ReportMetricView("Flagged for Review", str(flagged), str(flagged)),
            ReportMetricView("Blocked Payments", str(blocked), str(blocked)),
            ReportMetricView("Fraud-Affected Rate", str(fraud_affected_rate), f"{fraud_affected_rate:.1f}%", suffix="%", decimals=1),
            ReportMetricView("At-Risk Value", str(at_risk_value), f"SGD {at_risk_value:.2f}", "SGD ", decimals=2),
        )
        secondary_title = "Fraud Disposition"
        secondary_summary = (
            f"{flagged} awaiting review · {blocked} blocked · "
            f"{other_outcomes} unaffected"
        )
        secondary_labels = ("Flagged for review", "Blocked", "Unaffected")
        secondary_values = (flagged, blocked, other_outcomes)
        secondary_type = "doughnut"
        secondary_label = "Payments"

    return AdminReportView(
        title=REPORT_TYPES[report_type],
        range_label=range_label,
        total_value=total_value,
        total_volume=total_volume,
        successful=successful,
        failed=failed,
        flagged=flagged,
        in_progress=in_progress,
        success_rate=success_rate,
        failure_rate=failure_rate,
        primary_chart_title=primary_title,
        primary_chart_label=primary_label,
        daily_labels=tuple(day.strftime("%d %b") for day in days),
        daily_values=primary_values,
        outcome_values=(successful, failed, flagged, in_progress),
        metrics=metrics,
        secondary_chart_title=secondary_title,
        secondary_chart_summary=secondary_summary,
        secondary_chart_type=secondary_type,
        secondary_chart_label=secondary_label,
        secondary_chart_labels=secondary_labels,
        secondary_chart_values=secondary_values,
    )
