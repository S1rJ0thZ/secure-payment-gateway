from sqlalchemy.dialects.mysql import INTEGER

from database import db


class AuditLog(db.Model):
    """Append-only history of security and account activity."""

    __tablename__ = "audit_logs"

    log_id = db.Column(
        INTEGER(unsigned=True),
        primary_key=True,
        autoincrement=True,
    )
    actor_id = db.Column(
        INTEGER(unsigned=True),
        db.ForeignKey("users.user_id", ondelete="SET NULL", onupdate="CASCADE"),
        nullable=True,
        index=True,
    )
    target_id = db.Column(
        INTEGER(unsigned=True),
        db.ForeignKey("users.user_id", ondelete="SET NULL", onupdate="CASCADE"),
        nullable=True,
        index=True,
    )
    action = db.Column(db.String(100), nullable=False, index=True)
    entity_type = db.Column(db.String(50), nullable=False, index=True)
    entity_id = db.Column(db.String(64), nullable=True)
    ip_address = db.Column(db.String(45), nullable=True)
    timestamp = db.Column(
        db.TIMESTAMP,
        nullable=False,
        server_default=db.func.current_timestamp(),
        index=True,
    )
    # "metadata" is reserved by SQLAlchemy's declarative API, so the Python
    # attribute uses a different name while mapping to the diagram's column.
    metadata_json = db.Column("metadata", db.JSON, nullable=True)
    previous_hash = db.Column(db.String(64), nullable=False)
    entry_hash = db.Column(db.String(64), nullable=False)
