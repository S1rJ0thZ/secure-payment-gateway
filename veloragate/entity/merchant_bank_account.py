"""Verified bank accounts that can receive a merchant's settlements."""

from sqlalchemy import select
from sqlalchemy.dialects.mysql import INTEGER

from database import db


class MerchantBankAccount(db.Model):
    """Represent a merchant bank account used for settlements."""

    __tablename__ = "merchant_bank_accounts"

    merchant_bank_account_id = db.Column(
        INTEGER(unsigned=True), primary_key=True, autoincrement=True
    )
    merchant_id = db.Column(
        INTEGER(unsigned=True),
        db.ForeignKey("merchants.user_id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
        index=True,
    )
    bank_code = db.Column(db.String(20), nullable=False)
    encrypted_account_number = db.Column(db.Text, nullable=False)
    account_number_fingerprint = db.Column(db.String(64), nullable=False)
    last_four = db.Column(db.String(4), nullable=False)
    account_holder_name = db.Column(db.String(150), nullable=False)
    currency = db.Column(db.String(3), nullable=False, server_default="SGD")
    status = db.Column(
        db.Enum("verified", "disabled"), nullable=False, server_default="verified"
    )
    is_default = db.Column(db.Boolean, nullable=False, server_default=db.true())
    verified_at = db.Column(
        db.DateTime, nullable=False, server_default=db.func.current_timestamp()
    )
    created_at = db.Column(
        db.DateTime, nullable=False, server_default=db.func.current_timestamp()
    )
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        server_default=db.func.current_timestamp(),
        onupdate=db.func.current_timestamp(),
    )

    __table_args__ = (
        db.UniqueConstraint(
            "merchant_id",
            "bank_code",
            "account_number_fingerprint",
            name="uq_merchant_bank_account",
        ),
    )

    @classmethod
    def find_verified_default(cls, merchant_id: int) -> "MerchantBankAccount | None":
        """Return the verified default account with the highest ID, if any."""
        return db.session.scalar(
            select(cls)
            .where(
                cls.merchant_id == merchant_id,
                cls.status == "verified",
                cls.is_default.is_(True),
            )
            .order_by(cls.merchant_bank_account_id.desc())
            .limit(1)
        )
