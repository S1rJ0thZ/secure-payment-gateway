"""Tokenised customer cards. CVC is intentionally never represented here."""

from sqlalchemy.dialects.mysql import INTEGER

from database import db


class CustomerCardVault(db.Model):
    __tablename__ = "customer_card_vault"

    token_id = db.Column(db.String(64), primary_key=True)
    
    customer_id = db.Column(
        INTEGER(unsigned=True),
        db.ForeignKey("customers.user_id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
        index=True,
    )

    encrypted_pan = db.Column(db.Text, nullable=False)
    # A keyed fingerprint is used only to recognise an already-vaulted card.
    # It is not reversible and is never shown to users.
    pan_fingerprint = db.Column(db.String(64), nullable=False, index=True)

    key_version = db.Column(db.String(32), nullable=False, server_default="v1")

    card_network = db.Column(db.String(20), nullable=False)

    last_four_digits = db.Column(db.String(4), nullable=False)

    exp_month = db.Column(db.SmallInteger, nullable=False)

    exp_year = db.Column(db.SmallInteger, nullable=False)

    status = db.Column(
        db.Enum("active", "disabled"), nullable=False, server_default="active"
    )

    created_at = db.Column(
        db.DateTime, nullable=False, server_default=db.func.current_timestamp()
    )

    # UTC time of the latest scored payment attempt made with this card. The
    # fraud model uses it to derive transaction velocity without storing PANs.
    last_transaction_at = db.Column(db.DateTime, nullable=True)

    __table_args__ = (
        db.UniqueConstraint("customer_id", "pan_fingerprint", name="uq_vault_customer_pan"),
    )
