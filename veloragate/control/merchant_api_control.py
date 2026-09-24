"""Issue and manage merchant API credentials."""

import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from werkzeug.security import generate_password_hash

from control.audit_log_control import record_audit_log
from database import db
from entity.merchant import Merchant
from entity.merchant_api_key import MerchantAPIKey
from entity.merchant_bank_account import MerchantBankAccount


DEFAULT_SCOPES = ["payments:create", "payments:read"]
API_KEY_LIFETIME_DAYS = 90


@dataclass(frozen=True)
class IssuedCredential:
    key_id: int
    client_id: str
    client_secret: str
    scopes: list[str]
    expiry_time: datetime


@dataclass(frozen=True)
class CredentialResult:
    success: bool
    message: str
    credential: IssuedCredential | None = None


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _new_credential(merchant_id: int) -> tuple[MerchantAPIKey, str]:
    client_id = f"vg_test_client_{secrets.token_urlsafe(12)}"
    client_secret = f"vg_test_secret_{secrets.token_urlsafe(32)}"
    expiry_time = _utc_now() + timedelta(days=API_KEY_LIFETIME_DAYS)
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
    return db.session.execute(
        select(Merchant)
        .where(Merchant.user_id == merchant_id)
        .with_for_update()
    ).scalar_one_or_none()


def _issued_view(record: MerchantAPIKey, client_secret: str) -> IssuedCredential:
    return IssuedCredential(
        key_id=record.key_id,
        client_id=record.client_id,
        client_secret=client_secret,
        scopes=list(record.scopes),
        expiry_time=record.expiry_time,
    )


def _has_verified_settlement_account(merchant_id: int) -> bool:
    return db.session.scalar(
        select(MerchantBankAccount.merchant_bank_account_id).where(
            MerchantBankAccount.merchant_id == merchant_id,
            MerchantBankAccount.status == "verified",
            MerchantBankAccount.is_default.is_(True),
        )
    ) is not None


def list_credentials(merchant_id: int) -> list[MerchantAPIKey]:
    """Return this merchant's credentials, newest first."""
    try:
        return list(
            db.session.scalars(
                select(MerchantAPIKey)
                .where(MerchantAPIKey.merchant_id == merchant_id)
                .order_by(MerchantAPIKey.key_id.desc())
            )
        )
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

        if not _has_verified_settlement_account(merchant_id):
            db.session.rollback()
            return CredentialResult(
                False,
                "Add and verify a settlement bank account before generating API credentials.",
            )

        active_key = db.session.execute(
            select(MerchantAPIKey.key_id).where(
                MerchantAPIKey.merchant_id == merchant_id,
                MerchantAPIKey.status == "active",
            )
        ).scalar_one_or_none()
        if active_key is not None:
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
    """Revoke the active credential and issue a replacement."""
    try:
        if _lock_merchant(merchant_id) is None:
            db.session.rollback()
            return CredentialResult(False, "Merchant account could not be found.")

        if not _has_verified_settlement_account(merchant_id):
            db.session.rollback()
            return CredentialResult(
                False,
                "Add and verify a settlement bank account before rotating API credentials.",
            )

        db.session.execute(
            update(MerchantAPIKey)
            .where(
                MerchantAPIKey.merchant_id == merchant_id,
                MerchantAPIKey.status == "active",
            )
            .values(status="revoked")
        )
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
        record = db.session.execute(
            select(MerchantAPIKey).where(
                MerchantAPIKey.key_id == key_id,
                MerchantAPIKey.merchant_id == merchant_id,
            )
        ).scalar_one_or_none()
        if record is None:
            return CredentialResult(False, "API credential could not be found.")
        if record.status == "revoked":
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




# Validate API credentials and return access token
def validate_credentials() -> bool:
    return
