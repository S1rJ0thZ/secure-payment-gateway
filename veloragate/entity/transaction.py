"""Durable payment requests and their financial outcomes."""

from sqlalchemy.dialects.mysql import INTEGER

from database import db


class Transaction(db.Model):
    __tablename__ = "transactions"

    transaction_ref = db.Column(db.String(64), primary_key=True)
    merchant_id = db.Column(
        INTEGER(unsigned=True),
        db.ForeignKey("merchants.user_id", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=False,
        index=True,
    )
    # An intent can be created by a merchant before the redirected customer
    # authenticates, so this is assigned at checkout confirmation.
    customer_id = db.Column(
        INTEGER(unsigned=True),
        db.ForeignKey("customers.user_id", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=True,
        index=True,
    )
    payment_method_id = db.Column(
        INTEGER(unsigned=True),
        db.ForeignKey("payment_methods.method_id", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=True,
    )
    # Opaque vault identifier used to resume the same assessed card after an
    # OTP challenge. No PAN or fingerprint is copied into the transaction.
    card_token_id = db.Column(
        db.String(64),
        db.ForeignKey(
            "customer_card_vault.token_id", ondelete="RESTRICT", onupdate="CASCADE"
        ),
        nullable=True,
        index=True,
    )
    merchant_bank_account_id = db.Column(
        INTEGER(unsigned=True),
        db.ForeignKey("merchant_bank_accounts.merchant_bank_account_id", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=True,
    )
    parent_transaction_ref = db.Column(
        db.String(64),
        db.ForeignKey("transactions.transaction_ref", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=True,
    )
    order_reference = db.Column(db.String(128), nullable=False)
    # Browser-return address supplied by the authenticated merchant. This is
    # only used to present a post-payment link; it is never server-fetched.
    merchant_return_url = db.Column(db.String(2048), nullable=True)
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    currency = db.Column(db.String(3), nullable=False)
    transaction_type = db.Column(
        db.Enum("payment", "refund", "chargeback"),
        nullable=False,
        server_default="payment",
    )
    status = db.Column(
        db.Enum(
            "pending",
            "requires_otp",
            "processing",
            "approved",
            "declined",
            "blocked",
            "flagged",
            "unknown",
            "cancelled",
        ),
        nullable=False,
        server_default="pending",
        index=True,
    )
    idempotency_key = db.Column(db.String(64), nullable=False)
    checkout_expires_at = db.Column(db.DateTime, nullable=False)
    bank_authorisation_ref = db.Column(db.String(100))
    failure_code = db.Column(db.String(100))
    # Authorisation does not imply settlement. These fields are updated only
    # when a future settlement integration confirms its own outcome.
    settlement_status = db.Column(
        db.Enum("not_started", "pending", "settled", "failed"),
        nullable=False,
        server_default="not_started",
    )
    settlement_ref = db.Column(db.String(100), nullable=True)
    settled_at = db.Column(db.DateTime, nullable=True)
    settlement_failure_code = db.Column(db.String(100), nullable=True)
    # Exact velocity feature supplied to fraud scoring. NULL means the payment
    # has not reached the card-attempt stage yet; -1 means there was no known
    # previous transaction for the selected card.
    seconds_since_previous_transaction = db.Column(db.Float, nullable=True)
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
        db.UniqueConstraint("merchant_id", "idempotency_key", name="uq_txn_merchant_idempotency"),
    )
