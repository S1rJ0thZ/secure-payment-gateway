"""Load and run the exported fraud model without executing training code."""

import math
import os
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import joblib
import pandas as pd


DEFAULT_MODEL_PATH = (
    Path(__file__).resolve().parents[2]
    / "machine_learning"
    / "models"
    / "fraud_model.joblib"
)
EXPECTED_FEATURE_ORDER = (
    "category",
    "amt",
    "hour",
    "minute",
    "second",
    "day_of_week",
    "month",
    "age",
    "seconds_since_previous_transaction",
)
REQUIRED_BUNDLE_KEYS = {
    "model",
    "model_name",
    "model_version",
    "feature_order",
    "known_categories",
    "otp_threshold",
    "review_threshold",
}
NO_PREVIOUS_TRANSACTION_SECONDS = -1.0

_bundle = None
_bundle_path: Path | None = None
_bundle_lock = threading.Lock()


class FraudModelError(RuntimeError):
    """Raised when the fraud model cannot be loaded or safely evaluated."""


@dataclass(frozen=True)
class FraudModelResult:
    risk_score: float
    decision: str
    model_name: str
    model_version: str
    otp_threshold: float
    review_threshold: float
    feature_snapshot: dict[str, str | int | float]


def _configured_model_path() -> Path:
    configured = os.getenv("FRAUD_MODEL_PATH")
    return Path(configured).expanduser().resolve() if configured else DEFAULT_MODEL_PATH


def _validate_bundle(candidate) -> dict:
    if not isinstance(candidate, dict):
        raise FraudModelError("The fraud model file does not contain a model bundle.")

    missing_keys = sorted(REQUIRED_BUNDLE_KEYS - candidate.keys())
    if missing_keys:
        raise FraudModelError(
            "The fraud model bundle is missing: " + ", ".join(missing_keys)
        )
    if not callable(getattr(candidate["model"], "predict_proba", None)):
        raise FraudModelError("The fraud model does not support probability scoring.")
    if tuple(candidate["feature_order"]) != EXPECTED_FEATURE_ORDER:
        raise FraudModelError("The fraud model feature order is not supported.")

    try:
        otp_threshold = float(candidate["otp_threshold"])
        review_threshold = float(candidate["review_threshold"])
    except (TypeError, ValueError) as exc:
        raise FraudModelError("The fraud model thresholds are invalid.") from exc
    if not 0 <= otp_threshold <= review_threshold <= 1:
        raise FraudModelError("The fraud model thresholds are out of order.")

    categories = candidate["known_categories"]
    if not isinstance(categories, (list, tuple)) or not categories:
        raise FraudModelError("The fraud model has no known categories.")
    return candidate


def load_fraud_model(*, force_reload: bool = False) -> dict:
    """Load and validate the configured joblib bundle once per process."""
    global _bundle, _bundle_path

    model_path = _configured_model_path()
    with _bundle_lock:
        if not force_reload and _bundle is not None and _bundle_path == model_path:
            return _bundle
        if not model_path.is_file():
            raise FraudModelError(f"Fraud model file was not found: {model_path}")
        try:
            candidate = joblib.load(model_path)
        except Exception as exc:
            raise FraudModelError("The fraud model could not be loaded.") from exc
        _bundle = _validate_bundle(candidate)
        _bundle_path = model_path
        return _bundle


def _normalise_timestamp(timestamp: datetime) -> datetime:
    if not isinstance(timestamp, datetime):
        raise FraudModelError("Payment timestamp must be a datetime value.")
    if timestamp.tzinfo is not None:
        return timestamp.astimezone(UTC).replace(tzinfo=None)
    return timestamp


def score_payment(
    *,
    timestamp: datetime,
    category: str,
    amount: Decimal | int | float,
    customer_age: int,
    seconds_since_previous_transaction: int | float,
) -> FraudModelResult:
    """Score one payment and apply the thresholds exported with the model."""
    bundle = load_fraud_model()
    timestamp = _normalise_timestamp(timestamp)

    if category not in bundle["known_categories"]:
        raise FraudModelError("The merchant category is unknown to the fraud model.")
    try:
        amount_value = float(amount)
        age_value = int(customer_age)
        gap_value = float(seconds_since_previous_transaction)
    except (TypeError, ValueError) as exc:
        raise FraudModelError("The fraud model received invalid numeric input.") from exc
    if not math.isfinite(amount_value) or amount_value <= 0:
        raise FraudModelError("Payment amount must be a positive finite number.")
    if not 0 <= age_value <= 120:
        raise FraudModelError("Customer age is outside the supported range.")
    if not math.isfinite(gap_value) or (
        gap_value < 0 and gap_value != NO_PREVIOUS_TRANSACTION_SECONDS
    ):
        raise FraudModelError("Previous-transaction time must be -1 or non-negative.")

    features: dict[str, str | int | float] = {
        "category": category,
        "amt": amount_value,
        "hour": timestamp.hour,
        "minute": timestamp.minute,
        "second": timestamp.second,
        "day_of_week": timestamp.weekday(),
        "month": timestamp.month,
        "age": age_value,
        "seconds_since_previous_transaction": gap_value,
    }
    feature_frame = pd.DataFrame([features], columns=list(EXPECTED_FEATURE_ORDER))

    try:
        probability_rows = bundle["model"].predict_proba(feature_frame)
        risk_score = float(probability_rows[0, 1])
    except Exception as exc:
        raise FraudModelError("The fraud model could not score this payment.") from exc
    if not math.isfinite(risk_score) or not 0 <= risk_score <= 1:
        raise FraudModelError("The fraud model returned an invalid risk score.")

    otp_threshold = float(bundle["otp_threshold"])
    review_threshold = float(bundle["review_threshold"])
    if risk_score >= review_threshold:
        decision = "review"
    elif risk_score >= otp_threshold:
        decision = "otp"
    else:
        decision = "allow"

    return FraudModelResult(
        risk_score=risk_score,
        decision=decision,
        model_name=str(bundle["model_name"]),
        model_version=str(bundle["model_version"]),
        otp_threshold=otp_threshold,
        review_threshold=review_threshold,
        feature_snapshot=features,
    )
