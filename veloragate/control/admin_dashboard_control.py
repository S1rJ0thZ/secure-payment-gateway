"""Database-backed operational summary for the administrator dashboard."""

import csv
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from control.admin_service_control import APPROVED_BANKS
from control.audit_log_control import list_audit_logs
from control.timezone_control import SINGAPORE_TIME_ZONE, utc_to_singapore
from database import db
from entity.fraud_assessment import FraudAssessment
from entity.transaction import Transaction
from entity.user import User


MODEL_METADATA_PATH = (
    Path(__file__).resolve().parents[2]
    / "machine_learning"
    / "models"
    / "fraud_model_metadata.json"
)
MODEL_COMPARISON_PATH = MODEL_METADATA_PATH.with_name("model_comparison.csv")


@dataclass(frozen=True)
class DashboardEvent:
    title: str
    detail: str
    timestamp: datetime
    result: str

    @property
    def timestamp_singapore(self) -> datetime:
        return utc_to_singapore(self.timestamp)


@dataclass(frozen=True)
class AdminDashboardView:
    customer_count: int
    customers_this_month: int
    merchant_count: int
    merchants_this_month: int
    transactions_today: int
    payment_value_today: Decimal
    payment_value_change: float | None
    flagged_today: int
    flagged_percentage: float
    configured_banks: int
    hourly_labels: tuple[str, ...]
    hourly_values: tuple[int, ...]
    outcome_labels: tuple[str, ...]
    outcome_values: tuple[int, ...]
    recent_events: tuple[DashboardEvent, ...]
    database_status: str
    fraud_model_status: str
    fraud_model_detail: str
    fraud_model_name: str
    fraud_model_version: str
    fraud_model_trained_rows: int
    fraud_model_precision: float | None
    fraud_model_recall: float | None
    fraud_model_f1: float | None

    @property
    def chart_data(self) -> dict[str, dict[str, list[str] | list[int]]]:
        return {
            "hourly": {
                "labels": list(self.hourly_labels),
                "values": list(self.hourly_values),
            },
            "outcomes": {
                "labels": list(self.outcome_labels),
                "values": list(self.outcome_values),
            },
        }


def _utc_bounds_for_singapore_day(now: datetime) -> tuple[datetime, datetime]:
    now_singapore = now.astimezone(SINGAPORE_TIME_ZONE)
    start_singapore = now_singapore.replace(hour=0, minute=0, second=0, microsecond=0)
    start_utc = start_singapore.astimezone(UTC).replace(tzinfo=None)
    return start_utc, start_utc + timedelta(days=1)


def _utc_start_of_singapore_month(now: datetime) -> datetime:
    now_singapore = now.astimezone(SINGAPORE_TIME_ZONE)
    start_singapore = now_singapore.replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )
    return start_singapore.astimezone(UTC).replace(tzinfo=None)


def _fraud_model_health() -> tuple[
    str,
    str,
    str,
    str,
    int,
    float | None,
    float | None,
    float | None,
]:
    try:
        metadata = json.loads(MODEL_METADATA_PATH.read_text(encoding="utf-8"))
        version = str(metadata.get("model_version") or "version unknown")
        model_name = str(metadata.get("model_name") or "Fraud model")
        trained_rows = int(metadata.get("trained_rows") or 0)
        model_file = MODEL_METADATA_PATH.with_name("fraud_model.joblib")
        if not model_file.is_file():
            return (
                "Unavailable",
                "Model artifact is missing",
                model_name,
                version,
                trained_rows,
                None,
                None,
                None,
            )

        precision = recall = f1 = None
        with MODEL_COMPARISON_PATH.open(encoding="utf-8", newline="") as metrics_file:
            for row in csv.DictReader(metrics_file):
                if str(row.get("Model", "")).casefold() != model_name.casefold():
                    continue
                precision = float(row["Challenge Precision"])
                recall = float(row["Challenge Recall"])
                f1 = float(row["Challenge F1"])
                break
        return (
            "Ready",
            f"{model_name} · {version}",
            model_name,
            version,
            trained_rows,
            precision,
            recall,
            f1,
        )
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return (
            "Unavailable",
            "Model metadata could not be read",
            "Fraud model",
            "version unknown",
            0,
            None,
            None,
            None,
        )


def _recent_events() -> tuple[DashboardEvent, ...]:
    events = []
    for log in list_audit_logs(limit=5):
        result = str(log.metadata.get("result", "recorded")).lower()
        actor = log.actor_email or "System"
        action = log.action.replace(".", " ").replace("_", " ").title()
        target = log.target_email or (
            f"User #{log.target_id}" if log.target_id else log.entity_id
        )
        detail = f"{actor} · {target}" if target else actor
        events.append(
            DashboardEvent(
                title=action,
                detail=detail,
                timestamp=log.timestamp,
                result=result,
            )
        )
    return tuple(events)


def load_admin_dashboard(*, now: datetime | None = None) -> AdminDashboardView:
    """Return current account, payment, fraud, and audit activity."""
    current_time = now or datetime.now(UTC)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=UTC)
    today_start, tomorrow_start = _utc_bounds_for_singapore_day(current_time)
    yesterday_start = today_start - timedelta(days=1)
    month_start = _utc_start_of_singapore_month(current_time)

    latest_assessment = (
        select(
            FraudAssessment.transaction_ref.label("transaction_ref"),
            func.max(FraudAssessment.assessment_id).label("assessment_id"),
        )
        .group_by(FraudAssessment.transaction_ref)
        .subquery()
    )
    transaction_statement = (
        select(
            Transaction.status,
            Transaction.amount,
            Transaction.created_at,
            FraudAssessment.decision,
        )
        .outerjoin(
            latest_assessment,
            latest_assessment.c.transaction_ref == Transaction.transaction_ref,
        )
        .outerjoin(
            FraudAssessment,
            FraudAssessment.assessment_id == latest_assessment.c.assessment_id,
        )
        .where(
            Transaction.created_at >= today_start,
            Transaction.created_at < tomorrow_start,
        )
    )

    database_status = "Connected"
    try:
        customer_count = db.session.scalar(
            select(func.count(User.user_id)).where(
                User.role == "customer", User.account_status != "inactive"
            )
        ) or 0
        merchant_count = db.session.scalar(
            select(func.count(User.user_id)).where(
                User.role == "merchant", User.account_status != "inactive"
            )
        ) or 0
        customers_this_month = db.session.scalar(
            select(func.count(User.user_id)).where(
                User.role == "customer",
                User.account_status != "inactive",
                User.created_at >= month_start,
            )
        ) or 0
        merchants_this_month = db.session.scalar(
            select(func.count(User.user_id)).where(
                User.role == "merchant",
                User.account_status != "inactive",
                User.created_at >= month_start,
            )
        ) or 0
        transaction_rows = db.session.execute(transaction_statement).all()
        yesterday_value = db.session.scalar(
            select(func.coalesce(func.sum(Transaction.amount), 0)).where(
                Transaction.status == "approved",
                Transaction.created_at >= yesterday_start,
                Transaction.created_at < today_start,
            )
        ) or Decimal("0")
    except SQLAlchemyError:
        db.session.rollback()
        database_status = "Unavailable"
        customer_count = merchant_count = 0
        customers_this_month = merchants_this_month = 0
        transaction_rows = []
        yesterday_value = Decimal("0")

    hourly_values = [0] * 24
    successful = failed = flagged = in_progress = 0
    payment_value_today = Decimal("0")
    flagged_today = 0
    for status, amount, created_at, fraud_decision in transaction_rows:
        singapore_created = utc_to_singapore(created_at)
        hourly_values[singapore_created.hour] += 1
        is_flagged = status == "flagged" or fraud_decision == "review"
        if is_flagged:
            flagged_today += 1
            flagged += 1
        elif status == "approved":
            successful += 1
        elif status in {"declined", "blocked", "cancelled"}:
            failed += 1
        else:
            in_progress += 1
        if status == "approved":
            payment_value_today += amount

    transactions_today = len(transaction_rows)
    payment_value_change = None
    if yesterday_value:
        payment_value_change = float(
            ((payment_value_today - yesterday_value) / yesterday_value) * 100
        )
    flagged_percentage = (
        (flagged_today / transactions_today) * 100 if transactions_today else 0.0
    )
    (
        model_status,
        model_detail,
        model_name,
        model_version,
        model_trained_rows,
        model_precision,
        model_recall,
        model_f1,
    ) = _fraud_model_health()

    return AdminDashboardView(
        customer_count=int(customer_count),
        customers_this_month=int(customers_this_month),
        merchant_count=int(merchant_count),
        merchants_this_month=int(merchants_this_month),
        transactions_today=transactions_today,
        payment_value_today=payment_value_today,
        payment_value_change=payment_value_change,
        flagged_today=flagged_today,
        flagged_percentage=flagged_percentage,
        configured_banks=len(APPROVED_BANKS),
        hourly_labels=tuple(f"{hour:02d}:00" for hour in range(24)),
        hourly_values=tuple(hourly_values),
        outcome_labels=("Successful", "Failed", "Flagged", "In progress"),
        outcome_values=(successful, failed, flagged, in_progress),
        recent_events=_recent_events() if database_status == "Connected" else (),
        database_status=database_status,
        fraud_model_status=model_status,
        fraud_model_detail=model_detail,
        fraud_model_name=model_name,
        fraud_model_version=model_version,
        fraud_model_trained_rows=model_trained_rows,
        fraud_model_precision=model_precision,
        fraud_model_recall=model_recall,
        fraud_model_f1=model_f1,
    )
