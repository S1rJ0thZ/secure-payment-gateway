from sqlalchemy import select
from sqlalchemy.dialects.mysql import INTEGER
from werkzeug.security import check_password_hash

from database import db
from utc_clock import utc_now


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

    @property
    def effective_status(self) -> str:
        """Return the key's status, accounting for expiry at the current UTC time."""
        now = utc_now()
        if self.status == "active" and self.expiry_time is not None and self.expiry_time <= now:
            return "expired"
        return self.status

    def authenticates(self, client_secret: str) -> bool:
        """Check that this key is usable and its stored hash matches the supplied secret."""
        return self.effective_status == "active" and check_password_hash(
            self.client_secret_hash, client_secret
        )

    @classmethod
    def find_by_client_id(cls, client_id: str) -> "MerchantAPIKey | None":
        """Look up a credential by its unique client ID."""
        return db.session.scalar(select(cls).where(cls.client_id == client_id))

    @classmethod
    def find_owned(cls, merchant_id: int, key_id: int) -> "MerchantAPIKey | None":
        """Look up a key only if it belongs to the specified merchant."""
        return db.session.execute(
            select(cls).where(cls.key_id == key_id, cls.merchant_id == merchant_id)
        ).scalar_one_or_none()

    @classmethod
    def list_for_merchant(cls, merchant_id: int) -> list["MerchantAPIKey"]:
        """Return the merchant's credentials in descending key ID order."""
        return list(
            db.session.scalars(
                select(cls).where(cls.merchant_id == merchant_id).order_by(cls.key_id.desc())
            )
        )

    @classmethod
    def list_usable_for_update(cls, merchant_id: int) -> list["MerchantAPIKey"]:
        """Lock the merchant's active-status rows and return the unexpired keys."""
        records = db.session.scalars(
            select(cls)
            .where(cls.merchant_id == merchant_id, cls.status == "active")
            .with_for_update()
        )
        return [record for record in records if record.effective_status == "active"]
