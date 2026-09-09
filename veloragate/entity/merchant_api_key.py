from sqlalchemy.dialects.mysql import INTEGER

from database import db


class MerchantAPIKey(db.Model):
    """API credential issued to a registered merchant."""

    __tablename__ = "merchant_api_keys"

    key_id = db.Column(
        INTEGER(unsigned=True),
        primary_key=True,
        autoincrement=True,
    )
    merchant_id = db.Column(
        INTEGER(unsigned=True),
        db.ForeignKey("merchants.user_id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
        index=True,
    )
    client_id = db.Column(db.String(64), nullable=False, unique=True, index=True)
    client_secret_hash = db.Column(db.String(255), nullable=False)
    scopes = db.Column(db.JSON, nullable=False)
    status = db.Column(
        db.Enum("active", "revoked"),
        nullable=False,
        server_default="active",
        index=True,
    )
    expiry_time = db.Column(db.TIMESTAMP, nullable=True)
    creation_time = db.Column(
        db.TIMESTAMP,
        nullable=False,
        server_default=db.func.current_timestamp(),
    )
    last_used_at = db.Column(db.TIMESTAMP, nullable=True)
