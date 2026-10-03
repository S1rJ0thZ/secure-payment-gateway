from sqlalchemy.dialects.mysql import INTEGER

from database import db


class SimulatedBank(db.Model):
    """A simulated financial institution that can authorise payments."""

    __tablename__ = "simulated_bank_details"

    # Each bank service has its own database, so the external code is the
    # singleton configuration row's natural key.
    bank_code = db.Column(db.String(20), primary_key=True)
    bank_name = db.Column(db.String(150), nullable=False)
    api_key_hash = db.Column(db.String(255), nullable=False)
    status = db.Column(db.Enum("active", "inactive"), nullable=False, server_default="active")
    created_at = db.Column(db.DateTime, nullable=False, server_default=db.func.current_timestamp())


class SimulatedBankCustomer(db.Model):
    """A customer record owned by one simulated bank.

    ``customer_reference`` is the bank-issued customer identifier. Email and
    phone are attributes/contact channels, not identity keys. The same person
    may therefore have a different customer reference at another bank.
    """

    __tablename__ = "simulated_bank_customers"

    customer_id = db.Column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    customer_reference = db.Column(db.String(32), unique=True, nullable=False)
    full_name = db.Column(db.String(150), nullable=False)
    email = db.Column(db.String(255))
    phone_number = db.Column(db.String(32))
    date_of_birth = db.Column(db.Date)
    status = db.Column(db.Enum("active", "restricted", "closed"), nullable=False, server_default="active")
    created_at = db.Column(db.DateTime, nullable=False, server_default=db.func.current_timestamp())

    __table_args__ = (
        db.Index("idx_bank_customer_email", "email"),
        db.Index("idx_bank_customer_phone", "phone_number"),
    )


class SimulatedBankAccount(db.Model):
    """A financial account owned by a bank customer.

    Customer profile data is intentionally normalised into
    ``simulated_bank_customers`` so a customer can own multiple accounts
    without duplicating their name, email and phone on every account row.
    """

    __tablename__ = "simulated_bank_accounts"

    account_id = db.Column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    customer_id = db.Column(
        INTEGER(unsigned=True),
        db.ForeignKey("simulated_bank_customers.customer_id", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=False,
    )
    account_number = db.Column(db.String(34), unique=True, nullable=False)
    card_number_hash = db.Column(db.String(255), nullable=True)
    account_type = db.Column(db.Enum("savings", "current"), nullable=False, server_default="savings")
    balance = db.Column(db.Numeric(12, 2), nullable=False, server_default="0.00")
    currency = db.Column(db.String(3), nullable=False, server_default="SGD")
    status = db.Column(db.Enum("active", "frozen", "closed"), nullable=False, server_default="active")
    created_at = db.Column(db.DateTime, nullable=False, server_default=db.func.current_timestamp())


class BankAuthorisation(db.Model):
    """Audit record of every authorisation decision made by a simulated bank."""

    __tablename__ = "bank_authorisations"

    authorisation_id = db.Column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    account_id = db.Column(
        INTEGER(unsigned=True),
        db.ForeignKey("simulated_bank_accounts.account_id", ondelete="SET NULL", onupdate="CASCADE"),
    )
    transaction_ref = db.Column(db.String(64), nullable=False, index=True)
    idempotency_key = db.Column(db.String(64), unique=True, nullable=False)
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    currency = db.Column(db.String(3), nullable=False, server_default="SGD")
    decision = db.Column(db.Enum("approved", "declined", "error"), nullable=False)
    decline_reason = db.Column(db.String(100))
    signature = db.Column(db.String(64), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, server_default=db.func.current_timestamp())


class BankDebit(db.Model):
    """A completed debit of the account linked to an authorisation."""

    __tablename__ = "bank_debits"

    debit_id = db.Column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    debit_op_key = db.Column(db.String(64), unique=True, nullable=False)
    authorisation_id = db.Column(
        INTEGER(unsigned=True),
        db.ForeignKey(
            "bank_authorisations.authorisation_id",
            name="fk_debits_authorisation",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        unique=True,
        nullable=False,
    )
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    currency = db.Column(db.CHAR(3), nullable=False)
    signature = db.Column(db.String(64), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, server_default=db.func.current_timestamp())

    __table_args__ = (
        db.CheckConstraint("amount > 0", name="ck_debits_amount"),
        {"mysql_engine": "InnoDB"},
    )


class BankReversal(db.Model):
    """A completed reversal of one debit."""

    __tablename__ = "bank_reversals"

    reversal_id = db.Column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    reversal_op_key = db.Column(db.String(64), unique=True, nullable=False)
    debit_id = db.Column(
        INTEGER(unsigned=True),
        db.ForeignKey(
            "bank_debits.debit_id",
            name="fk_reversals_debit",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        unique=True,
        nullable=False,
    )
    signature = db.Column(db.String(64), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, server_default=db.func.current_timestamp())

    __table_args__ = {"mysql_engine": "InnoDB"}


class BankCredit(db.Model):
    """A completed credit to a simulated bank account."""

    __tablename__ = "bank_credits"

    credit_id = db.Column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    credit_op_key = db.Column(db.String(64), unique=True, nullable=False)
    settlement_ref = db.Column(db.String(64), unique=True, nullable=False)
    account_id = db.Column(
        INTEGER(unsigned=True),
        db.ForeignKey(
            "simulated_bank_accounts.account_id",
            name="fk_credits_bank_account",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        nullable=False,
    )
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    currency = db.Column(db.CHAR(3), nullable=False)
    signature = db.Column(db.String(64), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, server_default=db.func.current_timestamp())

    __table_args__ = (
        db.CheckConstraint("amount > 0", name="ck_credits_amount"),
        {"mysql_engine": "InnoDB"},
    )


class BankOperationResult(db.Model):
    """A durable response for every completed or declined operation key."""

    __tablename__ = "bank_operation_results"

    operation_key = db.Column(db.String(64), primary_key=True)
    action = db.Column(db.Enum("debit", "credit", "reversal"), nullable=False)
    request_hash = db.Column(db.CHAR(64), nullable=False)
    status = db.Column(db.Enum("completed", "declined"), nullable=False)
    response_json = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, server_default=db.func.current_timestamp())

    __table_args__ = {"mysql_engine": "InnoDB"}
