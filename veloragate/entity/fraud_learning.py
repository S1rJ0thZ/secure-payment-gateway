"""Tables that record fraud outcomes and per-merchant baselines.

This sits alongside entity/fraud_assessment.py, it does not replace it.
FraudAssessment records what the model decided; these two record what
turned out to be true, and what makes one shared model fit a particular
merchant.

    FraudOutcome         what actually happened to an assessed payment.
                         A separate table rather than columns on
                         fraud_assessments, because that table is
                         append-only by design and an outcome arrives
                         later and can be revised by a stronger source.

    MerchantFraudProfile per-merchant spending baselines, contribution
                         quality, and the read-only token for the
                         evaluation widget a merchant embeds in their site.

PDPA basis for scoring a payment, per the PDPC Advisory Guidelines on Use
of Personal Data in AI Recommendation and Decision Systems (1 March 2024):
the Legitimate Interests Exception, whose First Schedule expressly names
detecting and preventing fraud.

Retention is the matching obligation. An assessment is linked to a
transaction and therefore to a person, so it is destroyed once the dispute
window closes; fraud_learning_control.purge_expired_assessments() is what
carries that out.
"""

import secrets

from sqlalchemy.dialects.mysql import INTEGER

from database import db


# ---------------------------------------------------------------------------
# 1. What actually happened
# ---------------------------------------------------------------------------

class FraudOutcome(db.Model):
    """The confirmed result of one assessed payment.

    fraud_assessments is append-only: it is the record of what the model
    said at the time, and nothing should rewrite it. An outcome is the
    opposite kind of fact. It arrives days or months later, from a
    chargeback or an administrator or the merchant, and a stronger source
    may supersede a weaker one. So it lives here, one row per assessment,
    and which of them is believed is decided here too.

    Without this table there is no supervised signal from live traffic,
    and there is nothing to measure the model against.
    """

    __tablename__ = "fraud_outcomes"

    outcome_id = db.Column(
        INTEGER(unsigned=True), primary_key=True, autoincrement=True
    )

    # One outcome per assessment. CASCADE, so an erasure that removes the
    # assessment removes the outcome with it and leaves nothing orphaned.
    assessment_id = db.Column(
        INTEGER(unsigned=True),
        db.ForeignKey(
            "fraud_assessments.assessment_id",
            ondelete="CASCADE",
            onupdate="CASCADE",
        ),
        nullable=False,
        unique=True,
        index=True,
    )

    label = db.Column(db.Enum("fraud", "legitimate"), nullable=False, index=True)

    # Where the label came from, which is also how much it is trusted.
    source = db.Column(
        db.Enum(
            "chargeback",
            "admin_review",
            "merchant_report",
            "otp_passed",
            "otp_abandoned",
            # Written by earlier versions only; nothing produces it now,
            # but stored rows may still carry it.
            "presumed_clean",
        ),
        nullable=False,
    )

    # Who supplied a merchant_report, for the contribution-quality checks.
    reported_by_merchant_id = db.Column(
        INTEGER(unsigned=True),
        db.ForeignKey("merchants.user_id", ondelete="SET NULL", onupdate="CASCADE"),
        nullable=True,
        index=True,
    )

    recorded_at = db.Column(
        db.DateTime, nullable=False, server_default=db.func.current_timestamp()
    )


    __table_args__ = (
    )

    def __repr__(self) -> str:
        return (
            f"<FraudOutcome assessment={self.assessment_id} "
            f"{self.label} via {self.source}>"
        )


# ---------------------------------------------------------------------------
# 2. Merchant baselines, contribution quality, and the embed token
# ---------------------------------------------------------------------------

class MerchantFraudProfile(db.Model):
    """What makes one shared model fit a particular merchant.

    A $40,000 invoice is routine for a B2B supplier and alarming for a
    cafe. The wrong fix is a model per merchant: one doing 500 payments a
    month sees roughly three fraud cases a month, nowhere near enough to
    train on, and a newly onboarded merchant has none at all.

    The right fix is one shared model given each amount RELATIVE to that
    merchant's own history. These baselines are that history.

    Note that amount_vs_merchant_median is NOT yet part of the model's
    feature list, and fraud_model_control._validate_bundle compares
    feature_order against EXPECTED_FEATURE_ORDER for exact equality, so
    adopting it takes a deliberate change in both places. Until then these
    baselines still earn their place: they drive the merchant metrics and
    the embedded widget, and they are what the ratio will be computed from
    on the day it is adopted.
    """

    __tablename__ = "merchant_fraud_profiles"

    merchant_id = db.Column(
        INTEGER(unsigned=True),
        db.ForeignKey("merchants.user_id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
    )

    median_amount = db.Column(db.Numeric(12, 2), nullable=True)
    p95_amount = db.Column(db.Numeric(12, 2), nullable=True)
    transaction_count = db.Column(INTEGER(unsigned=True), nullable=False, default=0)
    baselines_refreshed_at = db.Column(db.DateTime, nullable=True)

    # Below this, baselines are too noisy to trust and scoring stays on
    # absolute amounts. That is the correct behaviour for a merchant's
    # first weeks, not a limitation to work around.
    MINIMUM_HISTORY = 200

    # A merchant has a standing incentive to mark fraud as legitimate: a
    # flagged payment is a lost sale today, a chargeback is someone else's
    # problem next month. Disagreement with the gateway's own evidence is
    # tracked, and a merchant who disagrees too often stops being believed:
    # their reports are still accepted by the API and still logged, they
    # just no longer count towards anything.
    labels_submitted = db.Column(INTEGER(unsigned=True), nullable=False, default=0)
    labels_rejected = db.Column(INTEGER(unsigned=True), nullable=False, default=0)
    # Named for the original design, kept so no column has to be altered on
    # a live database. Read it as "their labels are believed".
    contributes_to_training = db.Column(db.Boolean, nullable=False, default=True)

    # Read-only and origin-restricted. Safe to place in a public page
    # because it unlocks aggregate counts only, never a transaction and
    # never a customer.
    embed_token = db.Column(db.String(64), nullable=True, unique=True, index=True)
    embed_allowed_origin = db.Column(db.String(255), nullable=True)
    embed_enabled = db.Column(db.Boolean, nullable=False, default=False)

    created_at = db.Column(
        db.DateTime, nullable=False, server_default=db.func.current_timestamp()
    )

    @property
    def has_usable_baselines(self) -> bool:
        return (
            self.median_amount is not None
            and self.transaction_count >= self.MINIMUM_HISTORY
        )

    @staticmethod
    def new_embed_token() -> str:
        # The prefix makes it obvious in a log or a support ticket that
        # this is a public read-only token, not a client secret.
        return "vg_embed_" + secrets.token_urlsafe(32)

    def __repr__(self) -> str:
        return (
            f"<MerchantFraudProfile merchant={self.merchant_id} "
            f"median={self.median_amount} n={self.transaction_count}>"
        )
