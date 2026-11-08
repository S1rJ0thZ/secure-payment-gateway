"""Issue and manage merchant API credentials."""

import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from werkzeug.security import generate_password_hash

from control.audit_log_control import record_audit_log
from database import db
from entity.merchant import Merchant
from entity.merchant_api_key import MerchantAPIKey
from entity.merchant_bank_account import MerchantBankAccount
from entity.user import User
from utc_clock import utc_now


DEFAULT_SCOPES = ["payments:create", "payments:read"]
API_KEY_LIFETIME_DAYS = 90
ROTATION_OVERLAP = timedelta(hours=24)


@dataclass(frozen=True)
class IssuedCredential:
    """Hold an issued credential and its plaintext secret for one-time display."""

    key_id: int
    client_id: str
    client_secret: str
    scopes: list[str]
    expiry_time: datetime


@dataclass(frozen=True)
class CredentialResult:
    """Report the outcome of a credential management operation."""

    success: bool
    message: str
    credential: IssuedCredential | None = None


def _new_credential(merchant_id: int) -> tuple[MerchantAPIKey, str]:
    """Build an unsaved credential and return its one-time plaintext secret."""
    client_id = f"vg_test_client_{secrets.token_urlsafe(12)}"
    client_secret = f"vg_test_secret_{secrets.token_urlsafe(32)}"
    expiry_time = utc_now() + timedelta(days=API_KEY_LIFETIME_DAYS)
    record = MerchantAPIKey(
        merchant_id=merchant_id,
        client_id=client_id,
        client_secret_hash=generate_password_hash(client_secret),
        scopes=list(DEFAULT_SCOPES),
        status="active",
        expiry_time=expiry_time,
    )
    return record, client_secret


def _lock_merchant(merchant_id: int) -> Merchant | None:
    """Lock the merchant row to serialize credential issuance and rotation."""
    return db.session.execute(
        select(Merchant)
        .where(Merchant.user_id == merchant_id)
        .with_for_update()
    ).scalar_one_or_none()


def _issued_view(record: MerchantAPIKey, client_secret: str) -> IssuedCredential:
    """Package the saved credential and plaintext secret for one-time display."""
    return IssuedCredential(
        key_id=record.key_id,
        client_id=record.client_id,
        client_secret=client_secret,
        scopes=list(record.scopes),
        expiry_time=record.expiry_time,
    )


def list_credentials(merchant_id: int) -> list[MerchantAPIKey]:
    """Return this merchant's credentials, newest first."""
    try:
        return MerchantAPIKey.list_for_merchant(merchant_id)
    except SQLAlchemyError:
        db.session.rollback()
        return []


def issue_credential(
    merchant_id: int, *, ip_address: str | None = None
) -> CredentialResult:
    """Issue the merchant's first credential, showing its secret once."""
    try:
        if _lock_merchant(merchant_id) is None:
            db.session.rollback()
            return CredentialResult(False, "Merchant account could not be found.")

        if MerchantBankAccount.find_verified_default(merchant_id) is None:
            db.session.rollback()
            return CredentialResult(
                False,
                "Add and verify a settlement bank account before generating API credentials.",
            )

        if MerchantAPIKey.list_usable_for_update(merchant_id):
            db.session.rollback()
            return CredentialResult(
                False,
                "An active credential already exists. Rotate it if the secret was lost.",
            )

        record, client_secret = _new_credential(merchant_id)
        db.session.add(record)
        db.session.flush()
        issued = _issued_view(record, client_secret)
        db.session.commit()
        record_audit_log(
            action="api_credential.generated",
            entity_type="api_credential",
            actor_id=merchant_id,
            target_id=merchant_id,
            entity_id=issued.key_id,
            ip_address=ip_address,
            metadata={"client_id": issued.client_id, "result": "success"},
        )
        return CredentialResult(True, "API credentials generated successfully.", issued)
    except IntegrityError:
        db.session.rollback()
        return CredentialResult(False, "A credential conflict occurred. Please try again.")
    except SQLAlchemyError:
        db.session.rollback()
        return CredentialResult(
            False, "API credential generation is temporarily unavailable."
        )


def rotate_credential(
    merchant_id: int, *, ip_address: str | None = None
) -> CredentialResult:
    """Issue a replacement and limit the previous key's remaining lifetime."""
    try:
        if _lock_merchant(merchant_id) is None:
            db.session.rollback()
            return CredentialResult(False, "Merchant account could not be found.")

        if MerchantBankAccount.find_verified_default(merchant_id) is None:
            db.session.rollback()
            return CredentialResult(
                False,
                "Add and verify a settlement bank account before rotating API credentials.",
            )

        usable_keys = MerchantAPIKey.list_usable_for_update(merchant_id)
        if len(usable_keys) > 1:
            db.session.rollback()
            return CredentialResult(
                False, "Wait for the previous credential to expire or revoke a key before rotating again."
            )

        if usable_keys:
            previous_key = usable_keys[0]
            deadline = utc_now() + ROTATION_OVERLAP
            if previous_key.expiry_time is None or deadline < previous_key.expiry_time:
                previous_key.expiry_time = deadline
        record, client_secret = _new_credential(merchant_id)
        db.session.add(record)
        db.session.flush()
        issued = _issued_view(record, client_secret)
        db.session.commit()
        record_audit_log(
            action="api_credential.rotated",
            entity_type="api_credential",
            actor_id=merchant_id,
            target_id=merchant_id,
            entity_id=issued.key_id,
            ip_address=ip_address,
            metadata={"client_id": issued.client_id, "result": "success"},
        )
        return CredentialResult(True, "API credentials rotated successfully.", issued)
    except IntegrityError:
        db.session.rollback()
        return CredentialResult(False, "A credential conflict occurred. Please try again.")
    except SQLAlchemyError:
        db.session.rollback()
        return CredentialResult(False, "API credential rotation is temporarily unavailable.")


def revoke_credential(
    merchant_id: int, key_id: int, *, ip_address: str | None = None
) -> CredentialResult:
    """Revoke one credential owned by this merchant."""
    try:
        record = MerchantAPIKey.find_owned(merchant_id, key_id)
        if record is None:
            db.session.rollback()
            return CredentialResult(False, "API credential could not be found.")
        if record.status == "revoked":
            db.session.rollback()
            return CredentialResult(False, "That API credential is already revoked.")

        client_id = record.client_id
        record.status = "revoked"
        db.session.commit()
        record_audit_log(
            action="api_credential.revoked",
            entity_type="api_credential",
            actor_id=merchant_id,
            target_id=merchant_id,
            entity_id=key_id,
            ip_address=ip_address,
            metadata={"client_id": client_id, "result": "success"},
        )
        return CredentialResult(True, "API credential revoked successfully.")
    except SQLAlchemyError:
        db.session.rollback()
        return CredentialResult(False, "API credential revocation is temporarily unavailable.")



def authenticate_credential(client_id: str, client_secret: str) -> Merchant | None:
    """Authenticate an active merchant and record the key's last use."""
    if not client_id or not client_secret:
        return None

    try:
        key = MerchantAPIKey.find_by_client_id(client_id)
        if key is None or not key.authenticates(client_secret):
            return None

        merchant = db.session.get(Merchant, key.merchant_id)
        user = db.session.get(User, key.merchant_id)
        if merchant is None or user is None or user.account_status != "active":
            return None

        key.last_used_at = utc_now()
        db.session.commit()
        return merchant
    except SQLAlchemyError:
        db.session.rollback()
        return None
