# Payment methods
#
# File name: payment_method.py

from sqlalchemy.dialects.mysql import INTEGER
from database import db



class PaymentMethod(db.Model):
    """A supported, administratively configurable payment route."""

    __tablename__ = "payment_methods"

    method_id = db.Column(
        INTEGER(unsigned=True),
        primary_key=True,
        autoincrement=True,
    )

    method_code = db.Column(db.String(64), unique=True, nullable=False, index=True)

    method_type = db.Column(
        db.Enum("credit_card", "bank_transfer", "ewallet"),
        nullable=False,
    )

    provider_name = db.Column(
        db.String(255),
        nullable=False,
    )

    api_endpoint = db.Column(
        db.String(255),
        nullable=False,
    )

    # This selects a reviewed handler in application code. It is deliberately
    # not a Python import path supplied by an administrator.
    adapter_key = db.Column(db.String(64), nullable=False, server_default="card")

    is_active = db.Column(
        db.Boolean,
        default=True,
        nullable=False,
    )


# Changes:
# - Add:
#   * First_four bin
#   * client_id     (API creds)
#   * client_secret (API creds)
#
# - Rename to 'CardRouting'

