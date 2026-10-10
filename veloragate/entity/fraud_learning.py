"""Tables that let the fraud model learn, without duplicating what scores it.

This sits alongside entity/fraud_assessment.py, it does not replace it.
FraudAssessment already records what the model decided. These three tables
record what turned out to be true, what that means in a form safe to keep,
and what makes one shared model fit a particular merchant.

    FraudOutcome         what actually happened to an assessed payment.
                         A separate table rather than columns on
                         fraud_assessments, because that table is
                         append-only by design and an outcome arrives
                         later and can be revised by a stronger source.

    FraudTrainingRow     a training example with no data subject.
                         De-identified, so it can be kept for as long as
                         the model needs it. This is what retraining reads.

    MerchantFraudProfile per-merchant spending baselines, contribution
                         quality, and the read-only token for the
                         evaluation widget a merchant embeds in their site.

PDPA basis, per the PDPC Advisory Guidelines on Use of Personal Data in AI
Recommendation and Decision Systems (1 March 2024):

    Scoring a payment    Legitimate Interests Exception. The First Schedule
                         expressly names detecting and preventing fraud.

    Training the model   Business Improvement Exception. Improving an
                         existing service with personal data the
                         organisation already collected lawfully.

The Guidelines direct organisations to "anonymise datasets as far as
possible instead of using personal data", and to use only the attributes
and the volume actually required. FraudTrainingRow is that instruction
expressed as a table.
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
    and promotion into the training corpus is tracked here too.

    Without this table there is no supervised signal from live traffic,
    and retraining has nothing to learn from.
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

    # Set once this outcome has been copied into the de-identified corpus.
    # Purging an assessment before its outcome is promoted would discard a
    # label the gateway is entitled to keep in de-identified form.
    promoted_at = db.Column(db.DateTime, nullable=True, index=True)

    __table_args__ = (
        db.Index("ix_fraud_outcomes_promotion", "promoted_at", "recorded_at"),
    )

    def __repr__(self) -> str:
        return (
            f"<FraudOutcome assessment={self.assessment_id} "
            f"{self.label} via {self.source}>"
        )


# ---------------------------------------------------------------------------
# 2. The de-identified training corpus
# ---------------------------------------------------------------------------

class FraudTrainingRow(db.Model):
    """A training example with no data subject.

    Deliberately has NO foreign keys. A key would be a route back to an
    individual, which is the one thing this table must not have.

    What was removed, and why:

        customer_id       would make every row personal data
        merchant_id       would let one merchant's traffic be isolated and,
                          with an amount, point back to a single purchase
        transaction_ref   a direct key to the individual
        assessment_id     the same, one hop further
        exact date        a date plus an amount is close to a fingerprint;
                          only the month survives, as source_period
        exact age         replaced by a six-band range

    Identifiers are removed, not hashed. A hash is still a key: anyone
    holding the original can recompute it and match. Only removal makes the
    link unrecoverable, and only then can an erasure request honestly
    report that no training rows are affected.

    The feature columns mirror the model's feature_order exactly, so
    retraining needs no reconstruction and no gap-filling. Every one of
    them comes from the feature_snapshot the assessment already stored.
    """

    __tablename__ = "fraud_training_rows"

    row_id = db.Column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)

    # --- the model's own features, in feature_order ---
    category = db.Column(db.String(50), nullable=False, index=True)
    amt = db.Column(db.Numeric(12, 2), nullable=False)
    hour = db.Column(db.SmallInteger, nullable=False)
    minute = db.Column(db.SmallInteger, nullable=True)
    second = db.Column(db.SmallInteger, nullable=True)
    day_of_week = db.Column(db.SmallInteger, nullable=False)
    month = db.Column(db.SmallInteger, nullable=True)

    # 0 = under 25, 1 = 25-34, 2 = 35-44, 3 = 45-54, 4 = 55-64, 5 = 65+.
    # Retraining maps each band back to its midpoint, which is the scale
    # the model's "age" feature was trained on.
    age_band = db.Column(db.SmallInteger, nullable=True)

    seconds_since_previous_transaction = db.Column(db.Float, nullable=True)

    # Opt-in. Populated only once amount_vs_merchant_median is added to
    # the model's feature list; see MerchantFraudProfile below.
    amount_vs_merchant_median = db.Column(db.Float, nullable=True)

    # --- the label ---
    is_fraud = db.Column(db.Boolean, nullable=False, index=True)

    # A chargeback outranks a merchant's own report. Retraining weights
    # rows by this rather than treating every label as equal truth.
    label_confidence = db.Column(db.Float, nullable=False, default=1.0)

    scored_by_model = db.Column(db.String(64), nullable=True)

    # Month only, as YYYY-MM. Enough to order a chronological holdout,
    # not enough to pin a row to a day.
    source_period = db.Column(db.String(7), nullable=True, index=True)

    created_at = db.Column(
        db.DateTime, nullable=False, server_default=db.func.current_timestamp()
    )

    __table_args__ = (
        db.Index("ix_fraud_training_pull", "is_fraud", "source_period"),
        db.CheckConstraint(
            "label_confidence > 0 AND label_confidence <= 1",
            name="ck_fraud_training_rows_confidence",
        ),
    )

    def __repr__(self) -> str:
        return f"<FraudTrainingRow {self.category} {self.amt} fraud={self.is_fraud}>"


# ---------------------------------------------------------------------------
# 3. Merchant baselines, contribution quality, and the embed token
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
    # tracked, and a merchant who disagrees too often stops contributing.
    labels_submitted = db.Column(INTEGER(unsigned=True), nullable=False, default=0)
    labels_rejected = db.Column(INTEGER(unsigned=True), nullable=False, default=0)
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
