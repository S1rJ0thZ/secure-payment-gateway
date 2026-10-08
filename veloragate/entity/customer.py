from datetime import date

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
    date_of_birth = db.Column(db.Date, nullable=False)

    def age_on(self, reference_date: date | None = None) -> int:
        """Return the customer's age on a date without storing a stale age."""
        reference_date = reference_date or date.today()
        return reference_date.year - self.date_of_birth.year - (
            (reference_date.month, reference_date.day)
            < (self.date_of_birth.month, self.date_of_birth.day)
        )
