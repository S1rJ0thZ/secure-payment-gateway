from sqlalchemy.dialects.mysql import INTEGER

from database import db


class SimulatedBank(db.Model):
    """A simulated financial institution that can authorise payments."""

    __tablename__ = "simulated_banks"

    bank_id = db.Column(
        INTEGER(unsigned=True),
        primary_key=True,
        autoincrement=True,
    )
    bank_code = db.Column(db.String(20), unique=True, nullable=False)
    bank_name = db.Column(db.String(150), nullable=False)
    api_key_hash = db.Column(db.String(255), nullable=False)
    status = db.Column(
        db.Enum("active", "inactive"),
        nullable=False,
        server_default="active",
    )
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        server_default=db.func.current_timestamp(),
    )


class SimulatedBankAccount(db.Model):
    """An account held at a simulated bank.

    The bank keeps its own record of who holds each account. It deliberately
    holds no reference to a VeloraGate user, because a real financial
    institution does not share a customer table with a payment gateway. The
    gateway only ever identifies an account by its account number.
    """

    __tablename__ = "simulated_bank_accounts"

    account_id = db.Column(
        INTEGER(unsigned=True),
        primary_key=True,
        autoincrement=True,
    )
    bank_id = db.Column(
        INTEGER(unsigned=True),
        db.ForeignKey("simulated_banks.bank_id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
    )
    account_number = db.Column(db.String(34), unique=True, nullable=False)
    # The issuer identifies the demonstration card by a one-way password hash.
    # It does not store a raw PAN, and VeloraGate never stores this issuer data.
    card_number_hash = db.Column(db.String(255), unique=True, nullable=True)
    account_holder_name = db.Column(db.String(150), nullable=False)
    account_holder_email = db.Column(db.String(255))
    balance = db.Column(db.Numeric(12, 2), nullable=False, server_default="0.00")
    currency = db.Column(db.String(3), nullable=False, server_default="SGD")
    status = db.Column(
        db.Enum("active", "frozen", "closed"),
        nullable=False,
        server_default="active",
    )
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        server_default=db.func.current_timestamp(),
    )


class BankAuthorisation(db.Model):
    """Audit record of every authorisation decision made by a simulated bank."""

    __tablename__ = "bank_authorisations"

    authorisation_id = db.Column(
        INTEGER(unsigned=True),
        primary_key=True,
        autoincrement=True,
    )
    bank_id = db.Column(
        INTEGER(unsigned=True),
        db.ForeignKey("simulated_banks.bank_id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
    )
    account_id = db.Column(
        INTEGER(unsigned=True),
        db.ForeignKey(
            "simulated_bank_accounts.account_id", ondelete="SET NULL", onupdate="CASCADE"
        ),
    )
    transaction_ref = db.Column(db.String(64), nullable=False, index=True)
    idempotency_key = db.Column(db.String(64), unique=True, nullable=False)
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    currency = db.Column(db.String(3), nullable=False, server_default="SGD")
    decision = db.Column(
        db.Enum("approved", "declined", "error"),
        nullable=False,
    )
    decline_reason = db.Column(db.String(100))
    signature = db.Column(db.String(64), nullable=False)
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        server_default=db.func.current_timestamp(),
    )
