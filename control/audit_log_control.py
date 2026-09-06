"""Write append-only audit events and provide the administrator history view."""

import hashlib
import hmac
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from flask import current_app
from sqlalchemy import or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import aliased

from database import db
from entity.audit_log import AuditLog
from entity.user import User


logger = logging.getLogger(__name__)
MAX_AUDIT_ROWS = 200
AUDIT_HASH_VERSION = 1
GENESIS_HASH = "0" * 64


@dataclass(frozen=True)
class AuditLogView:
    log_id: int
    timestamp: datetime
    actor_id: int | None
    actor_email: str | None
    actor_role: str | None
    target_id: int | None
    target_email: str | None
    action: str
    entity_type: str
    entity_id: str | None
    ip_address: str | None
    metadata: dict[str, Any]


@dataclass(frozen=True)
class AuditChainVerificationResult:
    valid: bool
    checked_count: int
    message: str
    invalid_log_id: int | None = None


def _audit_hmac_key() -> bytes:
    """Derive a dedicated audit key from the application's stable secret."""
    secret_key = current_app.config.get("SECRET_KEY")
    if not secret_key:
        raise RuntimeError("SECRET_KEY is required for audit-log hashing")
    if isinstance(secret_key, str):
        secret_key = secret_key.encode("utf-8")
    return hmac.new(
        secret_key,
        b"veloragate:audit-log:hmac-key:v1",
        hashlib.sha256,
    ).digest()


def _canonical_timestamp(value: datetime) -> str:
    if value.tzinfo is not None:
        value = value.astimezone(UTC).replace(tzinfo=None)
    return value.isoformat(timespec="seconds") + "Z"


def _canonical_audit_payload(record: AuditLog) -> bytes:
    """Return a stable byte representation of every protected audit field."""
    payload = {
        "version": AUDIT_HASH_VERSION,
        "log_id": record.log_id,
        "actor_id": record.actor_id,
        "target_id": record.target_id,
        "action": record.action,
        "entity_type": record.entity_type,
        "entity_id": record.entity_id,
        "ip_address": record.ip_address,
        "timestamp": _canonical_timestamp(record.timestamp),
        "metadata": record.metadata_json,
        "previous_hash": record.previous_hash,
    }
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _calculate_entry_hash(record: AuditLog, key: bytes) -> str:
    return hmac.new(key, _canonical_audit_payload(record), hashlib.sha256).hexdigest()


def _latest_audit_log_for_update() -> AuditLog | None:
    return db.session.scalar(
        select(AuditLog)
        .order_by(AuditLog.log_id.desc())
        .limit(1)
        .with_for_update()
    )


def record_audit_log(
    *,
    action: str,
    entity_type: str,
    actor_id: int | None = None,
    target_id: int | None = None,
    entity_id: str | int | None = None,
    ip_address: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> bool:
    """Persist one event without allowing audit failure to break its action."""
    try:
        previous_record = _latest_audit_log_for_update()
        record = AuditLog(
            actor_id=actor_id,
            target_id=target_id,
            action=action[:100],
            entity_type=entity_type[:50],
            entity_id=str(entity_id)[:64] if entity_id is not None else None,
            ip_address=ip_address[:45] if ip_address else None,
            metadata_json=metadata or None,
            timestamp=datetime.now(UTC).replace(tzinfo=None, microsecond=0),
            previous_hash=(
                previous_record.entry_hash if previous_record is not None else GENESIS_HASH
            ),
            # A temporary value allows this transaction to obtain log_id even
            # when the database column is already NOT NULL.
            entry_hash=GENESIS_HASH,
        )
        db.session.add(record)
        db.session.flush()
        record.entry_hash = _calculate_entry_hash(record, _audit_hmac_key())
        db.session.commit()
        return True
    except (SQLAlchemyError, TypeError, ValueError, RuntimeError):
        db.session.rollback()
        logger.exception("Could not store audit event %s", action)
        return False


def verify_audit_chain() -> AuditChainVerificationResult:
    """Recalculate the complete chain and report the first invalid record."""
    try:
        records = list(
            db.session.scalars(select(AuditLog).order_by(AuditLog.log_id.asc()))
        )
        key = _audit_hmac_key()
        expected_previous_hash = GENESIS_HASH

        for position, record in enumerate(records, start=1):
            if not hmac.compare_digest(
                record.previous_hash or "", expected_previous_hash
            ):
                return AuditChainVerificationResult(
                    False,
                    position - 1,
                    f"Audit chain is broken before log {record.log_id}.",
                    record.log_id,
                )

            expected_entry_hash = _calculate_entry_hash(record, key)
            if not hmac.compare_digest(record.entry_hash or "", expected_entry_hash):
                return AuditChainVerificationResult(
                    False,
                    position - 1,
                    f"Audit log {record.log_id} has been changed.",
                    record.log_id,
                )
            expected_previous_hash = record.entry_hash

        return AuditChainVerificationResult(
            True,
            len(records),
            f"All {len(records)} audit records passed integrity verification.",
        )
    except (SQLAlchemyError, TypeError, ValueError, RuntimeError):
        db.session.rollback()
        logger.exception("Could not verify the audit chain")
        return AuditChainVerificationResult(
            False,
            0,
            "Audit integrity verification could not be completed.",
        )


def backfill_audit_hashes() -> AuditChainVerificationResult:
    """Hash all existing records in log-id order without changing event data."""
    try:
        records = list(
            db.session.scalars(
                select(AuditLog)
                .order_by(AuditLog.log_id.asc())
                .with_for_update()
            )
        )
        key = _audit_hmac_key()
        previous_hash = GENESIS_HASH

        for record in records:
            record.previous_hash = previous_hash
            record.entry_hash = _calculate_entry_hash(record, key)
            previous_hash = record.entry_hash

        db.session.commit()
    except (SQLAlchemyError, TypeError, ValueError, RuntimeError):
        db.session.rollback()
        logger.exception("Could not backfill the audit chain")
        return AuditChainVerificationResult(
            False,
            0,
            "Audit hash backfill failed; no changes were committed.",
        )

    return verify_audit_chain()


def list_audit_logs(
    *,
    search: str = "",
    actor_role: str = "",
    entity_type: str = "",
    limit: int = MAX_AUDIT_ROWS,
) -> list[AuditLogView]:
    """Return filtered audit history for the administrator portal."""
    actor = aliased(User)
    target = aliased(User)
    query = (
        select(AuditLog, actor.email, actor.role, target.email)
        .outerjoin(actor, AuditLog.actor_id == actor.user_id)
        .outerjoin(target, AuditLog.target_id == target.user_id)
    )

    cleaned_search = search.strip()
    if cleaned_search:
        pattern = f"%{cleaned_search}%"
        query = query.where(
            or_(
                AuditLog.action.ilike(pattern),
                AuditLog.entity_type.ilike(pattern),
                AuditLog.entity_id.ilike(pattern),
                AuditLog.ip_address.ilike(pattern),
                actor.email.ilike(pattern),
                target.email.ilike(pattern),
            )
        )
    if actor_role in {"customer", "merchant", "admin", "system"}:
        if actor_role == "system":
            query = query.where(AuditLog.actor_id.is_(None))
        else:
            query = query.where(actor.role == actor_role)
    cleaned_entity_type = entity_type.strip()
    if cleaned_entity_type:
        query = query.where(AuditLog.entity_type == cleaned_entity_type)

    try:
        rows = db.session.execute(
            query.order_by(AuditLog.timestamp.desc(), AuditLog.log_id.desc()).limit(
                min(max(limit, 1), MAX_AUDIT_ROWS)
            )
        ).all()
    except SQLAlchemyError:
        db.session.rollback()
        logger.exception("Could not load audit history")
        return []

    return [
        AuditLogView(
            log_id=record.log_id,
            timestamp=record.timestamp,
            actor_id=record.actor_id,
            actor_email=actor_email,
            actor_role=actor_role_value,
            target_id=record.target_id,
            target_email=target_email,
            action=record.action,
            entity_type=record.entity_type,
            entity_id=record.entity_id,
            ip_address=record.ip_address,
            metadata=record.metadata_json or {},
        )
        for record, actor_email, actor_role_value, target_email in rows
    ]


def list_audit_entity_types() -> list[str]:
    """Return the entity types currently present for the filter menu."""
    try:
        return list(
            db.session.scalars(
                select(AuditLog.entity_type)
                .distinct()
                .order_by(AuditLog.entity_type)
            )
        )
    except SQLAlchemyError:
        db.session.rollback()
        return []
