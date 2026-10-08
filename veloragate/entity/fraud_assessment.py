"""Durable, append-only fraud-model decisions for payment transactions."""

from sqlalchemy.dialects.mysql import INTEGER

from database import db


class FraudAssessment(db.Model):
    __tablename__ = "fraud_assessments"

    assessment_id = db.Column(
        INTEGER(unsigned=True), primary_key=True, autoincrement=True
    )
    transaction_ref = db.Column(
        db.String(64),
        db.ForeignKey(
            "transactions.transaction_ref", ondelete="RESTRICT", onupdate="CASCADE"
        ),
        nullable=False,
        index=True,
    )
    risk_score = db.Column(db.Float, nullable=False)
    decision = db.Column(
        db.Enum("allow", "otp", "review"), nullable=False, index=True
    )
    model_name = db.Column(db.String(100), nullable=False)
    model_version = db.Column(db.String(64), nullable=False, index=True)
    otp_threshold = db.Column(db.Float, nullable=False)
    review_threshold = db.Column(db.Float, nullable=False)
    # Preserve the exact non-card features used for this assessment so later
    # profile/category changes cannot rewrite the historical explanation.
    feature_snapshot = db.Column(db.JSON, nullable=False)
    assessed_at = db.Column(
        db.DateTime,
        nullable=False,
        server_default=db.func.current_timestamp(),
        index=True,
    )

    __table_args__ = (
        db.CheckConstraint(
            "risk_score >= 0 AND risk_score <= 1",
            name="ck_fraud_assessments_risk_score",
        ),
        db.CheckConstraint(
            "otp_threshold >= 0 AND otp_threshold <= review_threshold "
            "AND review_threshold <= 1",
            name="ck_fraud_assessments_thresholds",
        ),
    )
