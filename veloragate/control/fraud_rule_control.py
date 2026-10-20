"""Persist and evaluate administrator-configured supplementary fraud rules."""

from dataclasses import dataclass
from datetime import datetime, time
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from control.audit_log_control import record_audit_log
from database import db
from entity.audit_log import AuditLog


RULE_IDS = ("high-amount", "rapid-repeat", "high-risk-score", "unusual-time")
RULE_ACTIONS = {"otp", "review"}
ACTION_PRIORITY = {"allow": 0, "otp": 1, "review": 2}


@dataclass(frozen=True)
class FraudRuleConfiguration:
    rules: dict[str, dict[str, Any]]

    @property
    def active_count(self) -> int:
        return sum(bool(rule["enabled"]) for rule in self.rules.values())

    def as_dict(self) -> dict[str, dict[str, Any]]:
        return {rule_id: dict(values) for rule_id, values in self.rules.items()}


@dataclass(frozen=True)
class FraudRuleEvaluation:
    decision: str
    triggered_rules: tuple[str, ...]


DEFAULT_RULES = FraudRuleConfiguration(
    {
        "high-amount": {"enabled": False, "threshold": 5000, "action": "otp"},
        "rapid-repeat": {"enabled": False, "threshold": 60, "action": "otp"},
        "high-risk-score": {
            "enabled": False,
            "threshold": 56,
            "action": "review",
        },
        "unusual-time": {
            "enabled": False,
            "startTime": "22:00",
            "endTime": "06:00",
            "action": "otp",
        },
    }
)


def _integer_threshold(
    value: object, *, minimum: int, maximum: int
) -> int | None:
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    if number != number.to_integral_value() or not minimum <= number <= maximum:
        return None
    return int(number)


def _valid_time(value: object) -> str | None:
    try:
        parsed = datetime.strptime(str(value), "%H:%M")
    except (TypeError, ValueError):
        return None
    return parsed.strftime("%H:%M")


def normalise_fraud_rule_configuration(
    payload: object,
) -> FraudRuleConfiguration | None:
    if not isinstance(payload, dict) or set(payload) != set(RULE_IDS):
        return None

    normalised: dict[str, dict[str, Any]] = {}
    ranges = {
        "high-amount": (100, 20000),
        "rapid-repeat": (5, 600),
        "high-risk-score": (1, 100),
    }
    for rule_id in RULE_IDS:
        values = payload.get(rule_id)
        if not isinstance(values, dict) or not isinstance(values.get("enabled"), bool):
            return None
        action = str(values.get("action", "")).lower()
        if action not in RULE_ACTIONS:
            return None
        rule = {"enabled": values["enabled"], "action": action}
        if rule_id in ranges:
            minimum, maximum = ranges[rule_id]
            threshold = _integer_threshold(
                values.get("threshold"), minimum=minimum, maximum=maximum
            )
            if threshold is None:
                return None
            rule["threshold"] = threshold
        else:
            start_time = _valid_time(values.get("startTime"))
            end_time = _valid_time(values.get("endTime"))
            if start_time is None or end_time is None:
                return None
            rule["startTime"] = start_time
            rule["endTime"] = end_time
        normalised[rule_id] = rule
    return FraudRuleConfiguration(normalised)


def load_fraud_rule_configuration() -> FraudRuleConfiguration:
    """Load the latest valid audited configuration, or disabled defaults."""
    try:
        records = db.session.scalars(
            select(AuditLog)
            .where(
                AuditLog.action.in_(("fraud_rules.updated", "fraud_rules.reset")),
                AuditLog.entity_type == "fraud_rule",
            )
            .order_by(AuditLog.log_id.desc())
            .limit(20)
        )
        for record in records:
            metadata = record.metadata_json or {}
            configuration = normalise_fraud_rule_configuration(
                metadata.get("configuration")
            )
            if configuration is not None:
                return configuration
    except SQLAlchemyError:
        db.session.rollback()
    return FraudRuleConfiguration(DEFAULT_RULES.as_dict())


def save_fraud_rule_configuration(
    payload: object,
    *,
    actor_id: int,
    ip_address: str | None = None,
    reset: bool = False,
) -> FraudRuleConfiguration | None:
    configuration = (
        FraudRuleConfiguration(DEFAULT_RULES.as_dict())
        if reset
        else normalise_fraud_rule_configuration(payload)
    )
    if configuration is None:
        return None
    saved = record_audit_log(
        action="fraud_rules.reset" if reset else "fraud_rules.updated",
        entity_type="fraud_rule",
        actor_id=actor_id,
        entity_id="supplementary",
        ip_address=ip_address,
        metadata={
            "result": "success",
            "configuration": configuration.as_dict(),
        },
    )
    return configuration if saved else None


def _inside_time_window(current: time, start_value: str, end_value: str) -> bool:
    start = datetime.strptime(start_value, "%H:%M").time()
    end = datetime.strptime(end_value, "%H:%M").time()
    if start == end:
        return False
    if start < end:
        return start <= current < end
    return current >= start or current < end


def evaluate_supplementary_rules(
    *,
    model_decision: str,
    amount: Decimal,
    risk_score: float,
    transaction_time: datetime,
    seconds_since_previous_transaction: float,
) -> FraudRuleEvaluation:
    """Return the strongest model/rule decision and every matching rule."""
    configuration = load_fraud_rule_configuration()
    matches: list[str] = []
    chosen = model_decision

    for rule_id, rule in configuration.rules.items():
        if not rule["enabled"]:
            continue
        matched = False
        if rule_id == "high-amount":
            matched = amount > Decimal(rule["threshold"])
        elif rule_id == "rapid-repeat":
            matched = (
                seconds_since_previous_transaction >= 0
                and seconds_since_previous_transaction <= rule["threshold"]
            )
        elif rule_id == "high-risk-score":
            matched = risk_score * 100 >= rule["threshold"]
        elif rule_id == "unusual-time":
            matched = _inside_time_window(
                transaction_time.time(), rule["startTime"], rule["endTime"]
            )
        if not matched:
            continue
        matches.append(rule_id)
        if ACTION_PRIORITY[rule["action"]] > ACTION_PRIORITY[chosen]:
            chosen = rule["action"]

    return FraudRuleEvaluation(chosen, tuple(matches))
