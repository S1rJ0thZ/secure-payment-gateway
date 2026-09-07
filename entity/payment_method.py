# Payment methods
#
# File name: payment_method.py

from sqlalchemy.dialects.mysql import INTEGER
from database import db


class PaymentMethod(db.Model):
    __tablename__ = "payment_method"

    method_id = db.Column(
       INTEGER(unsigned=True),
       primary_key=True,
       autoincrement=True,
       ) 

    method_type = db.Column(
        db.Enum('credit_card', 'bank_transfer', 'ewallet'),
        nullable=False
    )

    provider_name = db.Column(
        db.String(255),
        nullable=False
    )

    api_endpoint = db.Column(
        db.String(255),
        nullable=False
    )

    is_active = db.Column(
        db.Boolean,
        default=True,
        nullable=False
    )