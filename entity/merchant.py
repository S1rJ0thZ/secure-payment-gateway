from sqlalchemy.dialects.mysql import INTEGER

from database import db


class Merchant(db.Model):
    """Merchant business profile linked one-to-one with a user account."""

    __tablename__ = "merchants"

    user_id = db.Column(
        INTEGER(unsigned=True),
        db.ForeignKey("users.user_id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
    )
    registration_num = db.Column(db.String(100), nullable=False)
    business_name = db.Column(db.String(200), nullable=False)
    business_type = db.Column(db.String(100), nullable=False)
    poc = db.Column(db.String(200))
