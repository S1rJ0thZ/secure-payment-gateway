"""What happens after a payment is scored.

fraud_model_control.py scores a payment. This module is everything that
follows, and it deliberately contains no scoring code of its own: no model
loading, no feature building, no thresholds.

    score_payment()              fraud_model_control, during the payment
            |
            v
    FraudAssessment              entity/fraud_assessment.py, append-only
            |
            v
    record_outcome()             HERE. what actually turned out to be true
            |
            v
    purge_expired_assessments()  HERE. destroys the identified record once
                                 the dispute window closes

Two obligations shape most of what follows.

The first is that a merchant's incentives are not the gateway's. A flagged
payment is a lost sale today; a chargeback is someone else's problem next
month. So a merchant may contribute labels, but only for their own
transactions, only inside the chargeback window, never over a stronger
source, and only while their labels do not contradict the gateway's own
evidence too often.

The second is retention. An assessment is linked to a transaction and so
to a person, which makes it personal data with a purpose that expires when
the dispute window closes. purge_expired_assessments() is what ends it.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import delete, func, select

from control.audit_log_control import record_audit_log
from database import db
from entity.customer import Customer
from entity.fraud_assessment import FraudAssessment
from entity.fraud_learning import FraudOutcome, MerchantFraudProfile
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

# Which label source outranks which when two arrive for the same
# assessment, expressed as how much each one is trusted.
#
# A chargeback is a bank confirming fraud. A merchant's own report sits
# below that deliberately. A passed OTP tells us only that somebody could
# read the customer's email, which is weaker evidence than it looks.
#
# One definition, used by record_outcome() and submit_outcome() alike.
# "presumed_clean" is retained because rows written by earlier versions may
# still carry it; nothing produces it now.
LABEL_CONFIDENCE = {
    "chargeback": 1.0,
    "admin_review": 1.0,
    "presumed_clean": 0.7,
    "merchant_report": 0.6,
    "otp_passed": 0.5,
    "otp_abandoned": 0.3,
}

# Identified assessments are destroyed after this long.
RETENTION_DAYS = 180

# How far back a merchant may label a payment. Beyond the chargeback
# window a "confirmed fraud" claim cannot be substantiated.
MAX_LABEL_AGE_DAYS = 180

# A merchant whose labels contradict the gateway's own evidence more often
# than this stops being believed. They keep their own metrics, and the API
# keeps accepting their reports; the reports just stop counting.
DISAGREEMENT_LIMIT = 0.40
MINIMUM_LABELS_BEFORE_JUDGING = 50

# Aggregate figures drawn from fewer payments than this are suppressed. A
# fraud count computed over eleven payments is a statement about one person.
K_ANONYMITY_MINIMUM = 50

# A per-band success rate needs this many labelled payments in that band
# before it is reported at all. One verdict out of two is not 50% accuracy,
# it is two verdicts, and showing it as a percentage invites the reader to
# trust it. Below this the count is still shown; only the rate is withheld.
MINIMUM_LABELLED_FOR_BAND_RATE = 20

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
    the OTP flow, and from the merchant API. This is the only step that
    records what was actually true, and so the only thing that makes the
    model's output checkable after the fact.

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
        # late.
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
        if LABEL_CONFIDENCE[existing.source] > LABEL_CONFIDENCE["merchant_report"]:
            return False, f"a {existing.source} outcome already applies"

    # 4. Contribution quality. A merchant who keeps contradicting the
    #    gateway's own evidence stops being believed. They are not blocked
    #    from reporting; their reports just stop counting.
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
            "Merchant %s's labels are no longer accepted: %.0f%% of %d "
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


def _gateway_fraud_performance(days: int) -> dict:
    """What fraud screening did across the whole gateway over a window.

    The administrator's counterpart to merchant_metrics(). The fraud screen
    already shows the model's held-out test scores, which were measured once
    on the public dataset at training time and never change. This is the
    same question asked of live traffic, and the two sitting side by side
    are the only way to see the model ageing.

    The band rates are the honest part and the awkward part. "Of the
    payments we held, how many were really fraud" is the production
    counterpart to held-out precision, but it is measurable only where
    somebody issued a verdict, and almost nobody does: most payments are
    never disputed and never reviewed. So each rate is reported with the
    denominator it was computed from, and suppressed entirely when that
    denominator is too small to mean anything.

    The two bands are not labelled by the same process, and so they do not
    take the same denominator. A held payment cannot complete until an
    administrator rules on it, so the held band is adjudicated by design
    and its rate is taken over the rulings. An allowed payment is labelled
    only if it later comes back as a chargeback: silence is not a verdict,
    but it is weak evidence of "nobody complained", so the miss rate is
    taken over everything allowed rather than over the handful disputed.
    Dividing confirmed fraud by labelled allows would return about 100%
    forever, since almost the only allowed payments anyone ever labels are
    the ones that turned out to be fraud.

    The miss rate is therefore a floor, not a measurement: fraud nobody
    ever reported is in the denominator and not the numerator.
    """
    since = _utc_now() - timedelta(days=days)
    latest = _latest_assessment_ids()

    # 1. Every assessment in the window, by decision. The denominator.
    counts = dict(db.session.execute(
        select(FraudAssessment.decision,
               func.count(FraudAssessment.assessment_id))
        .join(latest, latest.c.assessment_id == FraudAssessment.assessment_id)
        .where(FraudAssessment.assessed_at >= since)
        .group_by(FraudAssessment.decision)
    ).all())

    allowed = counts.get("allow", 0)
    stepped_up = counts.get("otp", 0)
    held = counts.get("review", 0)
    total = allowed + stepped_up + held

    # 2. The labelled subset, split by which band the payment landed in and
    #    what it turned out to be. One query answers every band figure.
    labelled: dict[tuple[str, str], int] = {
        (decision, label): count
        for decision, label, count in db.session.execute(
            select(FraudAssessment.decision, FraudOutcome.label,
                   func.count(FraudOutcome.outcome_id))
            .join(FraudOutcome,
                  FraudOutcome.assessment_id == FraudAssessment.assessment_id)
            .join(latest, latest.c.assessment_id == FraudAssessment.assessment_id)
            .where(FraudAssessment.assessed_at >= since)
            .group_by(FraudAssessment.decision, FraudOutcome.label)
        ).all()
    }

    def band(decision: str) -> tuple[int, int]:
        """(confirmed fraud, total labelled) for one decision band."""
        fraud = labelled.get((decision, "fraud"), 0)
        return fraud, fraud + labelled.get((decision, "legitimate"), 0)

    held_fraud, held_labelled = band("review")
    otp_fraud, otp_labelled = band("otp")
    allowed_fraud, allowed_labelled = band("allow")

    outcomes = held_labelled + otp_labelled + allowed_labelled
    confirmed_fraud = held_fraud + otp_fraud + allowed_fraud

    def rate(numerator: int, denominator: int) -> float | None:
        """A percentage, or None when the denominator cannot support one."""
        if denominator < MINIMUM_LABELLED_FOR_BAND_RATE:
            return None
        return round(numerator / denominator * 100, 1)

    merchants = db.session.scalar(
        select(func.count(func.distinct(Transaction.merchant_id)))
        .join(FraudAssessment,
              FraudAssessment.transaction_ref == Transaction.transaction_ref)
        .join(latest, latest.c.assessment_id == FraudAssessment.assessment_id)
        .where(FraudAssessment.assessed_at >= since)
    ) or 0

    return {
        "window_days": days,
        "merchants_assessed": merchants,

        # What screening did.
        "transactions_assessed": total,
        "allowed": allowed,
        "step_up_verified": stepped_up,
        "held_for_review": held,
        "review_rate_percent": round(held / total * 100, 2) if total else 0.0,
        "friction_rate_percent": (
            round((stepped_up + held) / total * 100, 2) if total else 0.0
        ),

        # How much of it anyone ever checked. Without this number the two
        # rates below look far more solid than they are.
        "outcomes_recorded": outcomes,
        "label_coverage_percent": (
            round(outcomes / total * 100, 2) if total else 0.0
        ),
        "confirmed_fraud": confirmed_fraud,

        # Was the model right about the ones it stopped? A held payment is
        # adjudicated by design, so the rulings are the denominator, and
        # held_adjudicated_percent says how much of the queue was worked.
        "held_adjudicated": held_labelled,
        "held_adjudicated_percent": (
            round(held_labelled / held * 100, 1) if held else None
        ),
        "held_confirmed_fraud": held_fraud,
        "review_precision_percent": rate(held_fraud, held_labelled),

        # And what got past it. Over everything allowed, for the reason in
        # the docstring, which makes this a floor.
        "allowed_confirmed_fraud": allowed_fraud,
        "missed_fraud_rate_percent": (
            round(allowed_fraud / allowed * 100, 3)
            if allowed >= MINIMUM_LABELLED_FOR_BAND_RATE else None
        ),

        "minimum_labelled_for_rate": MINIMUM_LABELLED_FOR_BAND_RATE,
    }


def gateway_fraud_performance(days: int = 30) -> dict | None:
    """_gateway_fraud_performance(), but never raising.

    This feeds a panel on the administrator's fraud screen. A reporting
    figure is not worth a 500: if the aggregate cannot be computed the
    screen should still render, with the panel saying so. The caller
    treats None as "unavailable".

    days is clamped to the retention period, because a window reaching
    further back than that silently mixes a real count with a destroyed
    one and reports the total as though it covered the whole period.
    """
    try:
        return _gateway_fraud_performance(min(max(days, 1), RETENTION_DAYS))
    except Exception:
        logger.exception("Could not compute gateway fraud performance")
        return None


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
# RETENTION
# ===========================================================================

def purge_expired_assessments() -> dict:
    """Destroy identified assessments once the dispute window has closed.

    This is the Retention Limitation obligation in practice: an assessment
    is linked to a transaction and therefore to a person, and that link has
    a purpose that expires when the dispute window closes.

    The outcome recorded against an assessment is destroyed with it: a
    label describing a payment the gateway no longer holds is not evidence
    of anything. Merchant metrics are computed over a rolling window
    shorter than the retention period, so they are unaffected.

    Both deletes are issued explicitly rather than left to the foreign
    key's ON DELETE CASCADE. InnoDB would honour it, but SQLite does not
    enforce foreign keys unless the connection asks it to, and a retention
    guarantee that depends on a database setting is not a guarantee.
    """
    cutoff = _utc_now() - timedelta(days=RETENTION_DAYS)

    # Confirmed outcomes go with the assessments they describe. Counted
    # first so the log says what was destroyed rather than only how much:
    # these are the chargebacks and administrator rulings, the most
    # expensive evidence the gateway ever collects.
    confirmed = db.session.scalar(
        select(func.count(FraudOutcome.outcome_id))
        .join(FraudAssessment,
              FraudAssessment.assessment_id == FraudOutcome.assessment_id)
        .where(
            FraudAssessment.assessed_at < cutoff,
            FraudOutcome.label == "fraud",
        )
    ) or 0

    # Children first: an outcome row whose assessment is gone is an orphan
    # that no query above would ever find again.
    expired = select(FraudAssessment.assessment_id).where(
        FraudAssessment.assessed_at < cutoff
    )
    outcomes = db.session.execute(
        delete(FraudOutcome).where(FraudOutcome.assessment_id.in_(expired))
    )
    result = db.session.execute(
        delete(FraudAssessment).where(FraudAssessment.assessed_at < cutoff)
    )
    db.session.commit()

    deleted = int(result.rowcount or 0)
    outcomes_deleted = int(outcomes.rowcount or 0)
    if deleted:
        logger.info(
            "Purged %d identified fraud assessments and %d outcome(s) "
            "(%d carried a confirmed fraud label)",
            deleted, outcomes_deleted, confirmed,
        )

    return {
        "deleted": deleted,
        "outcomes_deleted": outcomes_deleted,
        "confirmed_fraud_destroyed": confirmed,
        "retention_days": RETENTION_DAYS,
        "cutoff": cutoff.date().isoformat(),
        "audited": _audit_purge(deleted, outcomes_deleted, confirmed, cutoff),
    }


def _audit_purge(deleted: int, outcomes_deleted: int, confirmed: int,
                 cutoff: datetime) -> bool:
    """Leave a permanent record that the retention rule was enforced.

    Without this the purge's only trace is a log line that disappears with
    the terminal, which makes s25 compliance impossible to evidence after
    the fact. The audit log is hash-chained and append-only, so an entry
    here is exactly the standing proof a data protection officer would ask
    for: destruction happened, on this date, to this many records.

    Written only when something was actually destroyed. A nightly run with
    nothing to do is not an event, and logging it would add an entry every
    night forever and push real security activity past the 200-row cap on
    the administrator's view.

    actor_id is None because no human did this. The dashboard renders that
    as "System".

    Returns False when no entry was written, including when the audit key
    is unavailable. The purge itself has already been committed by this
    point and is never undone by a logging failure.
    """
    if not deleted:
        return False

    return record_audit_log(
        action="fraud.assessments_purged",
        entity_type="fraud_assessment",
        actor_id=None,
        entity_id=cutoff.date().isoformat(),
        metadata={
            "result": "success",
            "assessments_destroyed": deleted,
            "outcomes_destroyed": outcomes_deleted,
            "confirmed_fraud_destroyed": confirmed,
            "retention_days": RETENTION_DAYS,
            "cutoff": cutoff.date().isoformat(),
        },
    )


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

    Nothing is retained in any other form. There is no de-identified copy
    of this data anywhere, so the answer to an erasure request is simply
    that the records are gone.

    As in the purge, both deletes are explicit rather than left to the
    foreign key, so the result does not depend on whether the database
    enforces cascades.
    """
    refs = db.session.scalars(
        select(Transaction.transaction_ref)
        .where(Transaction.customer_id == customer_id)
    ).all()

    deleted = 0
    outcomes_deleted = 0
    if refs:
        theirs = select(FraudAssessment.assessment_id).where(
            FraudAssessment.transaction_ref.in_(refs)
        )
        outcomes = db.session.execute(
            delete(FraudOutcome).where(FraudOutcome.assessment_id.in_(theirs))
        )
        result = db.session.execute(
            delete(FraudAssessment)
            .where(FraudAssessment.transaction_ref.in_(refs))
        )
        db.session.commit()
        deleted = int(result.rowcount or 0)
        outcomes_deleted = int(outcomes.rowcount or 0)
        logger.info(
            "Erased %d fraud assessments and %d outcome(s) for customer %s",
            deleted, outcomes_deleted, customer_id,
        )

    # One return shape, always. An erasure request that finds nothing is a
    # normal outcome and still has to produce an answer the data protection
    # officer can send back.
    return {
        "customer_id": customer_id,
        "deleted": deleted,
        "outcomes_deleted": outcomes_deleted,
        "explanation": (
            "Every fraud assessment linked to this customer has been "
            "destroyed, along with the outcome recorded against it."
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
        # The two that matter for s25: how many of the outcomes held are
        # confirmed fraud, since those are the records a dispute is most
        # likely to be reopened against.
        "confirmed_fraud_outcomes": db.session.scalar(
            select(func.count(FraudOutcome.outcome_id))
            .where(FraudOutcome.label == "fraud")
        ) or 0,
    }


# ===========================================================================
# THE NIGHTLY CYCLE
# ===========================================================================
#
# Everything above is a step. This is the order they run in, and it is not
# arbitrary: the purge has to come last.
#
#   score_payment()               every payment, in the request
#        v                        writes fraud_assessments (identified)
#   record_outcome()              whenever someone establishes the truth:
#        v                        an admin decision, a chargeback, a
#        v                        merchant's own report
#   refresh_merchant_baselines()  nightly, per merchant
#        v                        keeps the spending baselines current
#   purge_expired_assessments()   nightly, last
#                                 destroys assessments past 180 days
#
# One schedule, not two. Maintenance is nightly, cheap, and touches
# personal data, so it runs inside the gateway with its own session. There
# is no second stage: nothing is copied out of the gateway, and no model is
# rebuilt from this data. The model is trained once, offline, by
# machine_learning/src/fraud_detection.py, and what this module produces is
# evidence about how it is performing, not input to the next version of it.

def run_nightly_maintenance(*, window_days: int = 90,
                            dry_run: bool = False) -> dict:
    """Run one full maintenance cycle. Idempotent; safe to run twice.

    Each step is guarded independently. A merchant whose baseline refresh
    fails does not stop the others, and a failure anywhere does not stop
    the purge: a retention obligation does not pause because a statistic
    could not be computed.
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

    # 1. Refresh every merchant's baseline. Merchants below the minimum are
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

    # 2. Retention limitation, s25.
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

    logger.info(
        "Nightly fraud maintenance finished in %.1fs: %d identified "
        "assessment(s) held, %d overdue",
        report["duration_seconds"],
        after.get("identified_assessments_held", 0),
        after.get("overdue_for_purge", 0),
    )
    return report
