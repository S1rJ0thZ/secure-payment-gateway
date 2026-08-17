from sqlalchemy.dialects.mysql import INTEGER

from database import db


class User(db.Model):
    """Entity mapped to the existing veloragate.users table."""

    __tablename__ = "users"

    user_id = db.Column(
        INTEGER(unsigned=True),
        primary_key=True,
        autoincrement=True,
    )
    email = db.Column(db.String(255), unique=True, nullable=False)
    phone_num = db.Column(db.String(20))
    password_hash = db.Column(db.String(255), nullable=False)
    account_status = db.Column(
        db.Enum("inactive", "active", "suspended"),
    )
    role = db.Column(
        db.Enum("customer", "merchant", "admin"),
        nullable=False,
    )
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        server_default=db.func.current_timestamp(),
    )
