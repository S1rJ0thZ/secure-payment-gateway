"""Create, deliver, and validate one-time passwords."""

import logging
import secrets
import string
from datetime import datetime, timedelta, timezone

'''
import bcrypt
'''
from werkzeug.security import generate_password_hash, check_password_hash   # Use a faster hash for OTPs
from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError

from control.email_control import send_otp_email
from control.audit_log_control import record_audit_log
from database import db
from entity.otp import OTP
from entity.user import User


logger = logging.getLogger(__name__)

OTP_LENGTH = 6
OTP_VALID_MINUTES = 3
OTP_MAX_ATTEMPTS = 3


def _utc_now_without_timezone() -> datetime:
    """Return UTC compatible with MySQL DATETIME, which has no timezone data."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def generate_otp_code(length: int = OTP_LENGTH) -> str:
    """Generate a cryptographically secure numeric OTP."""
    return "".join(secrets.choice(string.digits) for _ in range(length))


def hash_otp(otp: str) -> str:
    """Hash an OTP so the plaintext code is never stored in the database."""
    return generate_password_hash(otp)      # Old bcrypt generation: bcrypt.hashpw(otp.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def create_otp(
    user_id: int,
    tx_ref: str | None = None,
    ip_address: str | None = None,
) -> tuple[bool, str]:
    """Create one active OTP and email its plaintext value to the user."""
    try:
        user_email = db.session.execute(
            select(User.email).where(User.user_id == user_id)
        ).scalar_one_or_none()
    except SQLAlchemyError:
        db.session.rollback()
        logger.exception("Could not look up the OTP recipient for user %s", user_id)
        return False, "The account email could not be loaded"

    if not user_email:
        return False, "No email address was found for that account"

    otp = generate_otp_code()
    new_otp = OTP(
        user_id=user_id,
        tx_ref=tx_ref,
        otp_hash=hash_otp(otp),
        expiry_time=_utc_now_without_timezone()
        + timedelta(minutes=OTP_VALID_MINUTES),
        attempts_count=OTP_MAX_ATTEMPTS,
        is_active=True,
    )

    try:
        db.session.execute(
            update(OTP)
            .where(OTP.user_id == user_id, OTP.is_active.is_(True))
            .values(is_active=False)
        )
        db.session.add(new_otp)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        logger.exception("Could not store an OTP for user %s", user_id)
        return False, "The OTP could not be stored"

    try:
        email_sent = send_otp_email(user_email, otp)
    except Exception:
        logger.exception("Unexpected OTP email failure for user %s", user_id)
        email_sent = False

    if not email_sent:
        try:
            new_otp.is_active = False
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            logger.exception("Could not deactivate an undelivered OTP for user %s", user_id)
        return False, "The verification email could not be sent"

    record_audit_log(
        action="otp.issued",
        entity_type="otp",
        target_id=user_id,
        entity_id=new_otp.otp_id,
        ip_address=ip_address,
        metadata={
            "purpose": "transaction" if tx_ref else "registration",
            "result": "success",
        },
    )
    return True, "OTP successfully issued"


def _normalise_expiry(expiry_time: datetime) -> datetime:
    if expiry_time.tzinfo is None:
        return expiry_time
    return expiry_time.astimezone(timezone.utc).replace(tzinfo=None)


def _persist_otp_change(commit: bool) -> None:
    if commit:
        db.session.commit()
    else:
        db.session.flush()


def validate_otp(
    user_id: int,
    user_input: str,
    *,
    tx_ref: str | None = None,
    commit: bool = True,
) -> bool:
    """Validate one registration or transaction-specific OTP."""
    purpose_condition = OTP.tx_ref.is_(None) if tx_ref is None else OTP.tx_ref == tx_ref
    try:
        record = db.session.scalars(
            select(OTP).where(
                OTP.user_id == user_id,
                OTP.is_active.is_(True),
                purpose_condition,
            )
        ).one_or_none()
    except SQLAlchemyError:
        db.session.rollback()
        logger.exception("Could not load the active OTP for user %s", user_id)
        return False

    if record is None:
        return False

    expired = _utc_now_without_timezone() > _normalise_expiry(record.expiry_time)
    attempts_exhausted = record.attempts_count <= 0
    if expired or attempts_exhausted:
        try:
            record.is_active = False
            _persist_otp_change(commit)
        except SQLAlchemyError:
            db.session.rollback()
            logger.exception("Could not deactivate an expired OTP for user %s", user_id)
        return False

    try:
        # Hash password input and compare
        valid = check_password_hash(record.otp_hash, user_input)
        
        # Old bcrypt hash validation
        '''
        bcrypt.checkpw(
            user_input.encode("utf-8"), record.otp_hash.encode("utf-8")
        )
        '''

    except (AttributeError, TypeError, ValueError):
        valid = False

    if not valid:
        record.attempts_count = max(record.attempts_count - 1, 0)
        if record.attempts_count == 0:
            record.is_active = False
        try:
            _persist_otp_change(commit)
        except SQLAlchemyError:
            db.session.rollback()
            logger.exception("Could not update OTP attempts for user %s", user_id)
        return False

    try:
        record.is_active = False
        _persist_otp_change(commit)
    except SQLAlchemyError:
        db.session.rollback()
        logger.exception("Could not complete OTP verification for user %s", user_id)
        return False

    return True
