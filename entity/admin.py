from sqlalchemy.dialects.mysql import INTEGER

from database import db


class Admin(db.Model):
    """Administrator profile linked one-to-one with a user account."""

    __tablename__ = "admins"

    user_id = db.Column(
        INTEGER(unsigned=True),
        db.ForeignKey("users.user_id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
    )
    admin_name = db.Column(db.String(150), nullable=False)
    security_level = db.Column(db.Enum("1", "2", "3"), nullable=False)
