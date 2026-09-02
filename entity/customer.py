from sqlalchemy.dialects.mysql import INTEGER

from database import db


class Customer(db.Model):
    """Customer profile linked one-to-one with a user account."""

    __tablename__ = "customers"

    user_id = db.Column(
        INTEGER(unsigned=True),
        db.ForeignKey("users.user_id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
    )
    full_name = db.Column(db.String(150), nullable=False)
