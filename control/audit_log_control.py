"""Write append-only audit events and provide the administrator history view."""

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import aliased

from database import db
from entity.audit_log import AuditLog
from entity.user import User


logger = logging.getLogger(__name__)
MAX_AUDIT_ROWS = 200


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
        record = AuditLog(
            actor_id=actor_id,
            target_id=target_id,
            action=action[:100],
            entity_type=entity_type[:50],
            entity_id=str(entity_id)[:64] if entity_id is not None else None,
            ip_address=ip_address[:45] if ip_address else None,
            metadata_json=metadata or None,
        )
        db.session.add(record)
        db.session.commit()
        return True
    except (SQLAlchemyError, TypeError, ValueError):
        db.session.rollback()
        logger.exception("Could not store audit event %s", action)
        return False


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
