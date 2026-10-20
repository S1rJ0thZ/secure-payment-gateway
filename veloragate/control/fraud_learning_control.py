"""The feedback loop that turns scored payments into a better model.

fraud_model_control.py scores a payment. This module is everything that
happens afterwards, and it deliberately contains no scoring code of its
own: no model loading, no feature building, no thresholds. Where it needs
the model it imports fraud_model_control, so there is exactly one place
that knows the feature contract.

    score_payment()              fraud_model_control, during the payment
            |
            v
    FraudAssessment              entity/fraud_assessment.py, append-only
            |
            v
    record_outcome()             HERE. what actually turned out to be true
            |
            v
    promote_to_training_corpus() HERE. identified -> de-identified
            |
            v
    purge_expired_assessments()  HERE. destroys the identified copy
            |
            v
    retrain.py                   reads the de-identified corpus only

Two obligations shape most of what follows.

The first is that a merchant's incentives are not the gateway's. A flagged
payment is a lost sale today; a chargeback is someone else's problem next
month. So a merchant may contribute labels, but only for their own
transactions, only inside the chargeback window, never over a stronger
source, and only while their labels do not contradict the gateway's own
evidence too often.

The second is retention. An assessment is linked to a transaction and so
to a person, which makes it personal data with a purpose that expires when
the dispute window closes. The statistical value does not expire. Those
two facts are reconciled by promoting each labelled assessment into a
de-identified row and then destroying the identified one, in that order.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import delete, func, select

from database import db
from entity.customer import Customer
from entity.fraud_assessment import FraudAssessment
from entity.fraud_learning import (
    FraudOutcome,
    FraudTrainingRow,
    MerchantFraudProfile,
)
from entity.merchant import Merchant
from entity.transaction import Transaction

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    """Naive UTC, matching every DATETIME column in this schema.

    The gateway stores naive UTC throughout. Comparing a naive column
    against an aware datetime is the kind of mistake that passes a test
    and then writes rows eight hours out in Singapore.
    """
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ===========================================================================
# CONSTANTS
# ===========================================================================

# How much each label source is trusted when the model is retrained, and
# which source outranks which when two arrive for the same assessment.
#
# A chargeback is a bank confirming fraud. A merchant's own report sits
# below that deliberately. A passed OTP tells us only that somebody could
# read the customer's email, which is weaker evidence than it looks.
#
# One definition, used by record_outcome(), submit_outcome(), deidentify()
# and retrain.py alike.
LABEL_CONFIDENCE = {
    "chargeback": 1.0,
    "admin_review": 1.0,
    "presumed_clean": 0.7,
    "merchant_report": 0.6,
    "otp_passed": 0.5,
    "otp_abandoned": 0.3,
}

# A payment with no dispute after this long is treated as legitimate.
# Without this the corpus would be almost entirely fraud, because only
# fraud announces itself. Card scheme chargeback windows are ~120 days.
PRESUMED_CLEAN_AFTER_DAYS = 120

# An assessment is promoted only once its outcome can no longer change, so
# a late chargeback cannot arrive after the identified copy has been
# de-identified and find there is nothing left to correct.
SETTLE_BEFORE_PROMOTION_DAYS = 130

# But that reasoning only applies to outcomes that are still open. A
# chargeback IS the resolution of a dispute: there is no later event to
# wait for. Holding it for 130 days means the single most valuable label
# the gateway ever receives sits unused for four months, while fraud
# patterns move in weeks. Terminal outcomes therefore promote after a short
# buffer, which exists only to absorb a correction or a reversed ruling.
TERMINAL_OUTCOME_SOURCES = frozenset({"chargeback", "admin_review"})
SETTLE_TERMINAL_OUTCOME_DAYS = 7

# Identified assessments are destroyed after this long.
RETENTION_DAYS = 180

# How far back a merchant may label a payment. Beyond the chargeback
# window a "confirmed fraud" claim cannot be substantiated.
MAX_LABEL_AGE_DAYS = 180

# A merchant whose labels contradict the gateway's own evidence more often
# than this stops contributing to training. They keep their own metrics.
DISAGREEMENT_LIMIT = 0.40
MINIMUM_LABELS_BEFORE_JUDGING = 50

# Aggregate figures drawn from fewer payments than this are suppressed. A
# fraud count computed over eleven payments is a statement about one person.
K_ANONYMITY_MINIMUM = 50

# Under 25, 25-34, 35-44, 45-54, 55-64, 65 and over.
AGE_BAND_EDGES = (25, 35, 45, 55, 65)

# Below this many de-identified rows, a challenger trained on gateway data
# alone would be fitting noise. retrain.py keeps mixing in the public
# bootstrap dataset until the corpus passes this mark, which is what lets
# the product work from its very first merchant.
MINIMUM_CORPUS_FOR_RETRAINING = 5000

# Row count alone is a misleading readiness test, because what retraining
# actually needs is fraud cases. retrain.py holds back the most recent 25%
# as a chronological test set and refuses to compare two models on fewer
# than 10 fraud cases in it, so the corpus needs at least 40 overall.
#
# At a 0.58% base rate a 5,000-row corpus holds about 29 fraud cases and
# roughly 7 of them land in the holdout. Checking rows alone would report
# "ready to retrain" and retraining would then decline, which looks like a
# broken pipeline rather than an honest "not yet". Both are checked.
MINIMUM_FRAUD_FOR_RETRAINING = 40

# How many promotion batches one nightly run will work through. At the
# default batch size this clears 500,000 rows, which is far more backlog
# than a nightly cadence can accumulate; the limit exists only so a bug
# cannot turn the step into an unbounded loop.
PROMOTION_PASS_LIMIT = 100


def band_age(age) -> int | None:
    """Reduce an exact age to a band, so a date of birth cannot be recovered."""
    if age is None:
        return None
    try:
        age = int(age)
    except (TypeError, ValueError):
        return None

    for index, edge in enumerate(AGE_BAND_EDGES):
        if age < edge:
            return index
    return len(AGE_BAND_EDGES)


# ===========================================================================
# ASSESSMENT LOOKUP
# ===========================================================================

def _latest_assessment_ids():
    """A subquery of the newest assessment id per transaction.

    A transaction can carry more than one assessment row. Counting them
    all would inflate every metric, so each transaction contributes only
    its most recent. This mirrors what admin_transaction_control does.
    """
    return (
        select(func.max(FraudAssessment.assessment_id).label("assessment_id"))
        .group_by(FraudAssessment.transaction_ref)
        .subquery()
    )


def latest_assessment_for(transaction_ref: str) -> FraudAssessment | None:
    """The assessment that currently describes this transaction."""
    return db.session.scalar(
        select(FraudAssessment)
        .where(FraudAssessment.transaction_ref == transaction_ref)
        .order_by(FraudAssessment.assessment_id.desc())
        .limit(1)
    )


# ===========================================================================
# RECORDING OUTCOMES
# ===========================================================================

def record_outcome(transaction_ref: str, label: str, source: str, *,
                   merchant_id: int | None = None) -> bool:
    """Attach a confirmed outcome to a scored payment.

    Called from the admin review screen, from chargeback handling, from
    the OTP flow, and from the merchant API. This is the step that makes
    the training set grow.

    Returns True when the outcome was written. A False return is not an
    error: it means a stronger source had already spoken, or there was no
    assessment to attach to.
    """
    if label not in ("fraud", "legitimate"):
        raise ValueError("label must be 'fraud' or 'legitimate'")
    if source not in LABEL_CONFIDENCE:
        raise ValueError(f"unknown label source: {source}")

    try:
        assessment = latest_assessment_for(transaction_ref)
        if assessment is None:
            logger.warning("No fraud assessment found for %s", transaction_ref)
            return False

        existing = db.session.scalar(
            select(FraudOutcome).where(
                FraudOutcome.assessment_id == assessment.assessment_id
            )
        )

        if existing is None:
            db.session.add(FraudOutcome(
                assessment_id=assessment.assessment_id,
                label=label,
                source=source,
                reported_by_merchant_id=merchant_id,
                recorded_at=_utc_now(),
            ))
            db.session.commit()
            return True

        # A strong label must not be overwritten by a weaker one arriving
        # late, and a promoted label must not be rewritten at all: the
        # de-identified copy has already been taken and cannot be revised.
        if existing.promoted_at is not None:
            logger.info(
                "Outcome for %s already promoted; leaving it alone", transaction_ref
            )
            return False
        if LABEL_CONFIDENCE[existing.source] > LABEL_CONFIDENCE[source]:
            return False

        existing.label = label
        existing.source = source
        existing.reported_by_merchant_id = merchant_id
        existing.recorded_at = _utc_now()
        db.session.commit()
        return True

    except Exception:
        logger.exception("Could not record outcome for %s", transaction_ref)
        try:
            db.session.rollback()
        except Exception:
            pass
        return False


def mark_undisputed_as_clean(
    older_than_days: int = PRESUMED_CLEAN_AFTER_DAYS,
    batch_size: int = 5000,
) -> int:
    """Label old, undisputed payments as legitimate.

    Only fraud generates an explicit label, so without this the corpus
    would be almost all fraud and the model would learn that every payment
    is suspicious. Silence past the chargeback window is the legitimate
    label, and it is weighted lower than a confirmed one for exactly that
    reason. Run on a schedule.
    """
    try:
        cutoff = _utc_now() - timedelta(days=older_than_days)

        # Approved payments only. A declined or flagged payment that was
        # never completed is not evidence of anything.
        pending = db.session.scalars(
            select(FraudAssessment.assessment_id)
            .join(Transaction,
                  Transaction.transaction_ref == FraudAssessment.transaction_ref)
            .outerjoin(FraudOutcome,
                       FraudOutcome.assessment_id == FraudAssessment.assessment_id)
            .where(
                FraudOutcome.outcome_id.is_(None),
                FraudAssessment.assessed_at < cutoff,
                Transaction.status == "approved",
            )
            .limit(batch_size)
        ).all()

        now = _utc_now()
        for assessment_id in pending:
            db.session.add(FraudOutcome(
                assessment_id=assessment_id,
                label="legitimate",
                source="presumed_clean",
                recorded_at=now,
            ))
        db.session.commit()

        if pending:
            logger.info("Marked %d undisputed payments as legitimate", len(pending))
        return len(pending)

    except Exception:
        logger.exception("Could not mark undisputed payments as clean")
        try:
            db.session.rollback()
        except Exception:
            pass
        return 0


# ===========================================================================
# MERCHANT ONBOARDING AND BASELINES
# ===========================================================================

def get_or_create_profile(merchant_id: int) -> MerchantFraudProfile:
    profile = db.session.get(MerchantFraudProfile, merchant_id)
    if profile is None:
        profile = MerchantFraudProfile(merchant_id=merchant_id)
        db.session.add(profile)
        db.session.commit()
    return profile


def refresh_merchant_baselines(merchant_id: int, window_days: int = 90) -> dict:
    """Recompute this merchant's spending baselines from settled payments.

    Cheap enough to run nightly for every merchant. "approved" is the
    settled state in VeloraGate's transactions.status enum, which runs
    pending / requires_otp / processing / approved / declined / blocked /
    flagged / unknown / cancelled.
    """
    profile = get_or_create_profile(merchant_id)
    since = _utc_now() - timedelta(days=window_days)

    amounts = db.session.scalars(
        select(Transaction.amount).where(
            Transaction.merchant_id == merchant_id,
            Transaction.status == "approved",
            Transaction.created_at >= since,
        )
    ).all()

    if len(amounts) < MerchantFraudProfile.MINIMUM_HISTORY:
        profile.transaction_count = len(amounts)
        profile.baselines_refreshed_at = _utc_now()
        db.session.commit()
        return {
            "merchant_id": merchant_id,
            "transaction_count": len(amounts),
            "baselines_usable": False,
            "reason": (
                f"needs {MerchantFraudProfile.MINIMUM_HISTORY} settled payments, "
                f"has {len(amounts)}"
            ),
        }

    ordered = sorted(float(amount) for amount in amounts)
    median = ordered[len(ordered) // 2]
    p95 = ordered[min(int(len(ordered) * 0.95), len(ordered) - 1)]

    profile.median_amount = Decimal(str(round(median, 2)))
    profile.p95_amount = Decimal(str(round(p95, 2)))
    profile.transaction_count = len(ordered)
    profile.baselines_refreshed_at = _utc_now()
    db.session.commit()

    return {
        "merchant_id": merchant_id,
        "transaction_count": len(ordered),
        "median_amount": median,
        "p95_amount": p95,
        "baselines_usable": True,
    }


def merchant_scoring_context(merchant_id: int) -> dict:
    """The per-merchant values a merchant-relative feature would need.

    Returns {} for a merchant without enough history, which is the signal
    to score on absolute amounts instead. Nothing consumes this yet:
    amount_vs_merchant_median is not in the model's feature list, and
    fraud_model_control validates feature_order for exact equality. See
    the note on MerchantFraudProfile for what adopting it takes.
    """
    profile = db.session.get(MerchantFraudProfile, merchant_id)
    if profile is None or not profile.has_usable_baselines:
        return {}

    return {
        "merchant_median_amount": float(profile.median_amount),
        "merchant_p95_amount": float(profile.p95_amount),
    }


def global_amount_median() -> float | None:
    """The median approved payment across all merchants.

    The fallback a merchant-relative ratio needs for a merchant with no
    baseline of their own. Training uses the global median for a merchant
    it never saw, so serving has to do the same or the feature means
    something different at scoring time than it did at training time.
    """
    amounts = sorted(
        float(value)
        for value in db.session.scalars(
            select(Transaction.amount).where(Transaction.status == "approved")
        ).all()
    )
    return amounts[len(amounts) // 2] if amounts else None


# ===========================================================================
# MERCHANT CONTRIBUTIONS
# ===========================================================================

def validate_contribution(merchant_id: int, transaction_ref: str,
                          label: str) -> tuple[bool, str]:
    """Decide whether to accept a label a merchant has submitted.

    Four guards, each for a specific way this could be abused or simply
    be wrong.
    """
    assessment = latest_assessment_for(transaction_ref)
    if assessment is None:
        return False, "no fraud assessment exists for that transaction"

    # 1. Ownership. A merchant must not be able to label, or even confirm
    #    the existence of, another merchant's transaction.
    owner = db.session.scalar(
        select(Transaction.merchant_id)
        .where(Transaction.transaction_ref == transaction_ref)
    )
    if owner != merchant_id:
        return False, "transaction does not belong to this merchant"

    # 2. Age. Beyond the chargeback window the claim cannot be checked.
    age_days = (_utc_now() - assessment.assessed_at).days
    if age_days > MAX_LABEL_AGE_DAYS:
        return False, (
            f"transaction is {age_days} days old; labels are accepted for "
            f"{MAX_LABEL_AGE_DAYS} days"
        )

    # 3. Precedence. A bank or an administrator outranks the merchant.
    existing = db.session.scalar(
        select(FraudOutcome).where(
            FraudOutcome.assessment_id == assessment.assessment_id
        )
    )
    if existing is not None:
        if existing.promoted_at is not None:
            return False, "outcome is already part of the training corpus"
        if LABEL_CONFIDENCE[existing.source] > LABEL_CONFIDENCE["merchant_report"]:
            return False, f"a {existing.source} outcome already applies"

    # 4. Contribution quality. A merchant who keeps contradicting the
    #    gateway's own evidence stops feeding the model. They are not
    #    blocked from reporting; their reports just stop training it.
    profile = get_or_create_profile(merchant_id)
    if not profile.contributes_to_training:
        return False, "this merchant's labels are under review"

    return True, ""


def submit_outcome(merchant_id: int, transaction_ref: str, label: str) -> dict:
    """The merchant API's entry point for contributing a confirmed outcome."""
    if label not in ("fraud", "legitimate"):
        raise ValueError("label must be 'fraud' or 'legitimate'")

    accepted, reason = validate_contribution(merchant_id, transaction_ref, label)
    profile = get_or_create_profile(merchant_id)
    profile.labels_submitted = (profile.labels_submitted or 0) + 1

    if not accepted:
        profile.labels_rejected = (profile.labels_rejected or 0) + 1
        _reassess_contribution_quality(profile)
        db.session.commit()
        return {
            "accepted": False,
            "reason": reason,
            "transaction_ref": transaction_ref,
        }

    written = record_outcome(
        transaction_ref, label, "merchant_report", merchant_id=merchant_id
    )
    db.session.commit()

    return {
        "accepted": bool(written),
        "label": label,
        "transaction_ref": transaction_ref,
        "will_train_next_model": bool(written),
    }


def _reassess_contribution_quality(profile: MerchantFraudProfile) -> None:
    """Switch a merchant's training contribution off if it has gone bad."""
    submitted = profile.labels_submitted or 0
    if submitted < MINIMUM_LABELS_BEFORE_JUDGING:
        return

    rejection_rate = (profile.labels_rejected or 0) / submitted
    if rejection_rate > DISAGREEMENT_LIMIT and profile.contributes_to_training:
        profile.contributes_to_training = False
        logger.warning(
            "Merchant %s contributes no further training labels: %.0f%% of %d "
            "submissions were rejected",
            profile.merchant_id, rejection_rate * 100, submitted,
        )


# ===========================================================================
# METRICS
# ===========================================================================

def merchant_metrics(merchant_id: int, days: int = 30,
                     aggregate_only: bool = False) -> dict:
    """What fraud screening did for this merchant over a window.

    aggregate_only is for the widget a merchant embeds in a public page:
    counts and rates, nothing per-transaction.
    """
    since = _utc_now() - timedelta(days=days)
    latest = _latest_assessment_ids()

    rows = db.session.execute(
        select(FraudAssessment.decision, func.count(FraudAssessment.assessment_id))
        .join(latest, latest.c.assessment_id == FraudAssessment.assessment_id)
        .join(Transaction,
              Transaction.transaction_ref == FraudAssessment.transaction_ref)
        .where(
            Transaction.merchant_id == merchant_id,
            FraudAssessment.assessed_at >= since,
        )
        .group_by(FraudAssessment.decision)
    ).all()

    counts = {decision: count for decision, count in rows}
    allowed = counts.get("allow", 0)
    stepped_up = counts.get("otp", 0)
    held = counts.get("review", 0)
    total = allowed + stepped_up + held

    confirmed_fraud = db.session.scalar(
        select(func.count(FraudOutcome.outcome_id))
        .join(FraudAssessment,
              FraudAssessment.assessment_id == FraudOutcome.assessment_id)
        .join(latest, latest.c.assessment_id == FraudAssessment.assessment_id)
        .join(Transaction,
              Transaction.transaction_ref == FraudAssessment.transaction_ref)
        .where(
            Transaction.merchant_id == merchant_id,
            FraudAssessment.assessed_at >= since,
            FraudOutcome.label == "fraud",
        )
    ) or 0

    metrics = {
        "merchant_id": merchant_id,
        "window_days": days,
        "transactions_assessed": total,
        "allowed": allowed,
        "step_up_verified": stepped_up,
        "held_for_review": held,
        "confirmed_fraud": confirmed_fraud,
        "review_rate_percent": round(held / total * 100, 2) if total else 0.0,
        "friction_rate_percent": (
            round((stepped_up + held) / total * 100, 2) if total else 0.0
        ),
    }

    if aggregate_only:
        metrics = apply_k_anonymity(metrics)
        for key in ("merchant_id", "allowed", "held_for_review", "review_rate_percent"):
            metrics.pop(key, None)
        return metrics

    # One response shape, whether or not a profile row exists yet. A
    # merchant onboarded this morning has no profile until the nightly job
    # creates one, and a caller should not have to branch on that.
    profile = db.session.get(MerchantFraudProfile, merchant_id)

    metrics["baselines"] = {
        "median_amount": (
            float(profile.median_amount)
            if profile is not None and profile.median_amount is not None else None
        ),
        "p95_amount": (
            float(profile.p95_amount)
            if profile is not None and profile.p95_amount is not None else None
        ),
        "settled_payments_observed": profile.transaction_count if profile else 0,
        "minimum_required": MerchantFraudProfile.MINIMUM_HISTORY,
        "usable": bool(profile is not None and profile.has_usable_baselines),
        "refreshed_at": (
            profile.baselines_refreshed_at.isoformat()
            if profile is not None and profile.baselines_refreshed_at else None
        ),
    }
    metrics["contribution"] = {
        "labels_submitted": profile.labels_submitted if profile else 0,
        "labels_rejected": profile.labels_rejected if profile else 0,
        "contributes_to_training": (
            bool(profile.contributes_to_training) if profile else True
        ),
    }

    return metrics


def apply_k_anonymity(metrics: dict) -> dict:
    """Suppress aggregate figures drawn from too few payments.

    A fraud count computed over eleven payments is a statement about one
    person, however aggregated it looks. Below the threshold the shape of
    the response is kept but the numbers are withheld, so a caller never
    has to branch on which keys exist.
    """
    total = metrics.get("transactions_assessed", 0)
    if total >= K_ANONYMITY_MINIMUM:
        return metrics

    suppressed = dict(metrics)
    for name in (
        "confirmed_fraud", "held_for_review", "step_up_verified", "allowed",
        "review_rate_percent", "friction_rate_percent",
    ):
        if name in suppressed:
            suppressed[name] = None

    suppressed["suppressed"] = True
    suppressed["suppression_reason"] = (
        f"Figures are withheld below {K_ANONYMITY_MINIMUM} assessed "
        f"transactions, because small counts can describe a single person."
    )
    return suppressed


# ===========================================================================
# DE-IDENTIFICATION AND RETENTION
# ===========================================================================

def deidentify(assessment: FraudAssessment,
               outcome: FraudOutcome) -> FraudTrainingRow | None:
    """Turn one labelled assessment into a row with no data subject.

    Every feature comes from the snapshot the assessment already stored,
    so nothing is recomputed and nothing has to be reconstructed from
    history that may have moved on. Age is the only feature altered, and
    it is reduced to a band.
    """
    snapshot = assessment.feature_snapshot or {}
    category = snapshot.get("category")
    amount = snapshot.get("amt")

    if not category or amount is None:
        logger.warning(
            "Assessment %s has no usable feature snapshot; not promoted",
            assessment.assessment_id,
        )
        return None

    def number(key, cast=int):
        value = snapshot.get(key)
        if value is None:
            return None
        try:
            return cast(value)
        except (TypeError, ValueError):
            return None

    return FraudTrainingRow(
        category=str(category),
        amt=Decimal(str(round(float(amount), 2))),
        hour=number("hour") or 0,
        minute=number("minute"),
        second=number("second"),
        day_of_week=number("day_of_week") or 0,
        month=number("month"),
        age_band=band_age(snapshot.get("age")),
        seconds_since_previous_transaction=number(
            "seconds_since_previous_transaction", float
        ),
        amount_vs_merchant_median=number("amount_vs_merchant_median", float),
        is_fraud=(outcome.label == "fraud"),
        label_confidence=LABEL_CONFIDENCE.get(outcome.source, 0.5),
        scored_by_model=assessment.model_version,
        # Month only. A full date plus an amount narrows a row too far.
        source_period=assessment.assessed_at.strftime("%Y-%m"),
    )


def promote_to_training_corpus(batch_size: int = 5000) -> dict:
    """Copy settled, labelled assessments into the de-identified corpus.

    Run on a schedule, and always before purge_expired_assessments().

    Two waiting periods, because two kinds of outcome settle differently:

        chargeback, admin_review    7 days
            A chargeback is the resolution of a dispute, not a step in
            one, and an administrator's ruling is a decision already
            taken. Nothing further is pending, so the only reason to wait
            at all is to absorb a correction or a reversed ruling.

        everything else             130 days
            presumed_clean, otp_passed, otp_abandoned and merchant_report
            can all still be overturned by a chargeback that has not
            arrived yet. De-identifying one early would make that
            correction impossible, because the row would no longer be
            findable.

    This is what keeps adaptation ahead of the fraud. Confirmed fraud is
    both the rarest label and the most valuable one; making it wait four
    months was the difference between a model that trails current patterns
    by a week and one that trails them by a quarter.
    """
    now = _utc_now()
    open_cutoff = now - timedelta(days=SETTLE_BEFORE_PROMOTION_DAYS)
    terminal_cutoff = now - timedelta(days=SETTLE_TERMINAL_OUTCOME_DAYS)

    pairs = db.session.execute(
        select(FraudAssessment, FraudOutcome)
        .join(FraudOutcome,
              FraudOutcome.assessment_id == FraudAssessment.assessment_id)
        .where(
            FraudOutcome.promoted_at.is_(None),
            db.or_(
                db.and_(
                    FraudOutcome.source.in_(tuple(TERMINAL_OUTCOME_SOURCES)),
                    FraudOutcome.recorded_at < terminal_cutoff,
                ),
                FraudAssessment.assessed_at < open_cutoff,
            ),
        )
        .limit(batch_size)
    ).all()

    promoted = 0
    fast_tracked = 0
    for assessment, outcome in pairs:
        row = deidentify(assessment, outcome)
        if row is None:
            continue
        db.session.add(row)
        outcome.promoted_at = now
        promoted += 1
        if outcome.source in TERMINAL_OUTCOME_SOURCES:
            fast_tracked += 1

    db.session.commit()
    if promoted:
        logger.info(
            "Promoted %d assessments to the training corpus (%d confirmed "
            "outcomes on the %d-day path)",
            promoted, fast_tracked, SETTLE_TERMINAL_OUTCOME_DAYS,
        )

    return {
        "examined": len(pairs),
        "promoted": promoted,
        "confirmed_fast_tracked": fast_tracked,
        "open_outcomes_settled_before": open_cutoff.date().isoformat(),
        "confirmed_outcomes_settled_before": terminal_cutoff.date().isoformat(),
    }


def purge_expired_assessments() -> dict:
    """Destroy identified assessments once the dispute window has closed.

    This is the Retention Limitation obligation in practice. The
    de-identified rows created by promote_to_training_corpus() survive, so
    the model keeps its learning while the personal data does not persist.

    Outcomes cascade with their assessment, so the labels go too; the
    de-identified copy is what carries them forward.
    """
    cutoff = _utc_now() - timedelta(days=RETENTION_DAYS)

    unpromoted = db.session.scalar(
        select(func.count(FraudOutcome.outcome_id))
        .join(FraudAssessment,
              FraudAssessment.assessment_id == FraudOutcome.assessment_id)
        .where(
            FraudAssessment.assessed_at < cutoff,
            FraudOutcome.promoted_at.is_(None),
        )
    ) or 0

    if unpromoted:
        # Purging before promotion throws away labels the gateway is
        # entitled to keep in de-identified form, and they do not come
        # back. Promote first, then purge.
        logger.warning(
            "%d labelled assessments are past retention but not yet promoted; "
            "run promote_to_training_corpus() first",
            unpromoted,
        )

    result = db.session.execute(
        delete(FraudAssessment).where(FraudAssessment.assessed_at < cutoff)
    )
    db.session.commit()

    deleted = int(result.rowcount or 0)
    if deleted:
        logger.info("Purged %d identified fraud assessments", deleted)

    return {
        "deleted": deleted,
        "retention_days": RETENTION_DAYS,
        "cutoff": cutoff.date().isoformat(),
        "unpromoted_warning": unpromoted,
    }


# ===========================================================================
# INDIVIDUAL RIGHTS
# ===========================================================================

def export_customer_fraud_data(customer_id: int) -> dict:
    """Everything the fraud pipeline holds about one individual.

    Satisfies the Access Obligation, s21. Risk scores and decisions are
    included because the individual is entitled to know that a decision
    was made about them, and on what basis. The PDPC guidelines on AI
    decision systems are explicit that this extends to the factors
    considered, which is why the snapshot keys are listed.
    """
    rows = db.session.execute(
        select(
            FraudAssessment.transaction_ref,
            FraudAssessment.risk_score,
            FraudAssessment.decision,
            FraudAssessment.model_name,
            FraudAssessment.model_version,
            FraudAssessment.assessed_at,
            FraudAssessment.feature_snapshot,
            FraudOutcome.label,
        )
        .join(Transaction,
              Transaction.transaction_ref == FraudAssessment.transaction_ref)
        .outerjoin(FraudOutcome,
                   FraudOutcome.assessment_id == FraudAssessment.assessment_id)
        .where(Transaction.customer_id == customer_id)
        .order_by(FraudAssessment.assessed_at.desc())
    ).all()

    customer = db.session.get(Customer, customer_id)

    return {
        "customer_id": customer_id,
        "customer_name": customer.full_name if customer else None,
        "generated_at": _utc_now().isoformat(),
        "retention_policy_days": RETENTION_DAYS,
        "assessments": [
            {
                "transaction_ref": ref,
                "risk_score": float(score),
                "decision": decision,
                "assessed_by_model": f"{name} {version}",
                "assessed_at": at.isoformat(),
                "confirmed_outcome": outcome,
                "factors_considered": sorted((snapshot or {}).keys()),
            }
            for ref, score, decision, name, version, at, snapshot, outcome in rows
        ],
        "note": (
            "Assessments older than the retention period have been destroyed. "
            "Statistical patterns derived from them survive only in a "
            "de-identified form that cannot be traced to any individual."
        ),
    }


def erase_customer_fraud_data(customer_id: int) -> dict:
    """Destroy the identified fraud records held about one individual.

    The de-identified training rows are untouched, and honestly so: with
    no customer, merchant, transaction reference or date attached, they
    are no longer personal data and there is nothing in them to erase.
    That position only holds because de-identification was real removal
    rather than hashing.

    Outcomes cascade with their assessments.
    """
    refs = db.session.scalars(
        select(Transaction.transaction_ref)
        .where(Transaction.customer_id == customer_id)
    ).all()

    deleted = 0
    if refs:
        result = db.session.execute(
            delete(FraudAssessment)
            .where(FraudAssessment.transaction_ref.in_(refs))
        )
        db.session.commit()
        deleted = int(result.rowcount or 0)
        logger.info(
            "Erased %d fraud assessments for customer %s", deleted, customer_id
        )

    # One return shape, always. An erasure request that finds nothing is a
    # normal outcome and still has to produce an answer the data protection
    # officer can send back.
    return {
        "customer_id": customer_id,
        "deleted": deleted,
        "training_rows_affected": 0,
        "explanation": (
            "De-identified training rows carry no link to any individual "
            "and are therefore outside the scope of an erasure request."
        ),
    }


def retention_report() -> dict:
    """A snapshot for the data protection officer."""
    now = _utc_now()
    cutoff = now - timedelta(days=RETENTION_DAYS)

    return {
        "generated_at": now.isoformat(),
        "retention_days": RETENTION_DAYS,
        "identified_assessments_held": db.session.scalar(
            select(func.count(FraudAssessment.assessment_id))
        ) or 0,
        "overdue_for_purge": db.session.scalar(
            select(func.count(FraudAssessment.assessment_id))
            .where(FraudAssessment.assessed_at < cutoff)
        ) or 0,
        "outcomes_recorded": db.session.scalar(
            select(func.count(FraudOutcome.outcome_id))
        ) or 0,
        "awaiting_promotion": db.session.scalar(
            select(func.count(FraudOutcome.outcome_id))
            .where(FraudOutcome.promoted_at.is_(None))
        ) or 0,
        "deidentified_training_rows": db.session.scalar(
            select(func.count(FraudTrainingRow.row_id))
        ) or 0,
        # Counted separately because this, not the row total, is what
        # decides whether retraining can actually run.
        "deidentified_fraud_rows": db.session.scalar(
            select(func.count(FraudTrainingRow.row_id))
            .where(FraudTrainingRow.is_fraud.is_(True))
        ) or 0,
    }


# ===========================================================================
# THE AUTOMATION
# ===========================================================================
#
# Everything above is a step. This is the loop they form, and the order is
# not arbitrary: three of the four steps depend on the one before it.
#
#   score_payment()               every payment, in the request
#        v                        writes fraud_assessments (identified)
#   mark_undisputed_as_clean()    nightly
#        v                        silence becomes a legitimate label
#   refresh_merchant_baselines()  nightly, per merchant
#        v                        keeps the spending baselines current
#   promote_to_training_corpus()  nightly
#        v                        -> fraud_training_rows, de-identified
#   purge_expired_assessments()   nightly, AFTER promotion
#        v                        destroys the identified copy
#   retrain.py                    weekly, reads fraud_training_rows only
#
# Two schedules, not one. Maintenance is nightly, cheap, and touches
# personal data, so it runs inside the gateway with its own session.
# Retraining is weekly, expensive, and touches no personal data at all, so
# it runs as a separate process against the de-identified corpus. That
# separation is the PDPA argument and the operational argument at once.

def run_nightly_maintenance(*, window_days: int = 90,
                            dry_run: bool = False) -> dict:
    """Run one full maintenance cycle. Idempotent; safe to run twice.

    Each step is guarded independently. A merchant whose baseline refresh
    fails does not stop the others, and a failure anywhere does not stop
    promotion or purging: retention obligations do not pause because a
    statistic could not be computed.
    """
    started = _utc_now()
    report: dict = {
        "started_at": started.isoformat(),
        "dry_run": dry_run,
        "steps": {},
    }

    if dry_run:
        report["steps"]["before"] = retention_report()
        report["note"] = "No changes made. Re-run without dry_run to apply."
        return report

    # 1. Turn silence into legitimate labels.
    try:
        report["steps"]["labelled_clean"] = mark_undisputed_as_clean()
    except Exception:
        logger.exception("Nightly step failed: mark_undisputed_as_clean")
        report["steps"]["labelled_clean"] = {"error": "failed"}

    # 2. Refresh every merchant's baseline. Merchants below the minimum are
    #    reported rather than skipped silently: one stuck there for months
    #    is one whose baselines are doing nothing, and that is worth seeing.
    refreshed, insufficient, failed = 0, 0, 0
    try:
        for merchant_id in db.session.scalars(select(Merchant.user_id)).all():
            try:
                outcome = refresh_merchant_baselines(
                    merchant_id, window_days=window_days
                )
                if outcome.get("baselines_usable"):
                    refreshed += 1
                else:
                    insufficient += 1
            except Exception:
                logger.exception("Baseline refresh failed for %s", merchant_id)
                db.session.rollback()
                failed += 1
    except Exception:
        logger.exception("Nightly step failed: could not list merchants")

    report["steps"]["baselines"] = {
        "refreshed": refreshed,
        "insufficient_history": insufficient,
        "failed": failed,
        "minimum_history": MerchantFraudProfile.MINIMUM_HISTORY,
    }

    # 3. Identified -> de-identified. Before the purge, always, and
    #    REPEATEDLY until there is nothing left to promote.
    #
    #    promote_to_training_corpus() takes a batch, which is right for a
    #    single call but wrong as the whole step: with a backlog larger than
    #    one batch, the purge below would then destroy labelled rows that
    #    promotion had not reached yet, and those labels do not come back.
    #    That is not hypothetical — the first run against an existing
    #    system is exactly a backlog, and a single 5,000-row batch lost 116
    #    labels in testing.
    try:
        totals = {"examined": 0, "promoted": 0, "confirmed_fast_tracked": 0}
        passes = 0
        while passes < PROMOTION_PASS_LIMIT:
            outcome = promote_to_training_corpus()
            passes += 1
            for key in totals:
                totals[key] += outcome.get(key, 0)
            totals.update({
                key: value for key, value in outcome.items()
                if key.endswith("_settled_before")
            })
            if not outcome.get("promoted"):
                break

        totals["passes"] = passes
        if passes >= PROMOTION_PASS_LIMIT:
            # Still work outstanding. Say so loudly rather than let the
            # purge below quietly eat the remainder.
            totals["incomplete"] = True
            logger.warning(
                "Promotion stopped after %d passes with work outstanding; "
                "run the job again before the next purge",
                passes,
            )
        report["steps"]["promoted"] = totals
    except Exception:
        logger.exception("Nightly step failed: promote_to_training_corpus")
        db.session.rollback()
        report["steps"]["promoted"] = {"error": "failed"}

    # 4. Retention limitation, s25.
    try:
        report["steps"]["purged"] = purge_expired_assessments()
    except Exception:
        logger.exception("Nightly step failed: purge_expired_assessments")
        db.session.rollback()
        report["steps"]["purged"] = {"error": "failed"}

    try:
        report["steps"]["after"] = retention_report()
    except Exception:
        logger.exception("Could not produce a retention report")

    finished = _utc_now()
    report["finished_at"] = finished.isoformat()
    report["duration_seconds"] = round((finished - started).total_seconds(), 2)

    after = report["steps"].get("after", {})
    corpus = after.get("deidentified_training_rows", 0)
    fraud_rows = after.get("deidentified_fraud_rows", 0)

    report["corpus_rows"] = corpus
    report["corpus_fraud_rows"] = fraud_rows

    # Both gates, so this never promises retraining that retrain.py will
    # then refuse. The fraud count is the binding one in practice.
    report["ready_to_retrain"] = (
        corpus >= MINIMUM_CORPUS_FOR_RETRAINING
        and fraud_rows >= MINIMUM_FRAUD_FOR_RETRAINING
    )
    report["retrain_blocked_by"] = (
        None if report["ready_to_retrain"]
        else "rows" if corpus < MINIMUM_CORPUS_FOR_RETRAINING
        else "fraud_cases"
    )

    logger.info(
        "Nightly fraud maintenance finished in %.1fs: %d training rows held "
        "(%d fraud), retraining %s",
        report["duration_seconds"], corpus, fraud_rows,
        "viable" if report["ready_to_retrain"] else "not yet viable",
    )
    return report
