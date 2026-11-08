"""Verify and securely store merchant settlement bank accounts."""

import hashlib
import hmac
import json
import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

import requests
from cryptography.fernet import Fernet
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from control.audit_log_control import record_audit_log
from database import db
from entity.merchant import Merchant
from entity.merchant_bank_account import MerchantBankAccount


SUPPORTED_BANKS = {
    "BANKA": "Simulated Bank A",
    "BANKB": "Simulated Bank B",
    "BANKC": "Simulated Bank C",
}


def tls_verify_for(url: str) -> bool | str:
    """Select the local FYP CA or the system trust store for HTTPS."""
    parsed = urlparse(url)
    if parsed.scheme.lower() != "https":
        return True

    default_ca = (
        Path(__file__).resolve().parents[2]
        / "certificates"
        / "local"
        / "ca"
        / "fyp-root-ca.crt"
    )
    configured_ca = os.getenv("TLS_CA_CERT_FILE")
    if configured_ca:
        ca_file = Path(configured_ca)
    elif parsed.hostname and parsed.hostname.endswith(".test"):
        ca_file = default_ca
    else:
        return True

    if not ca_file.is_file():
        raise RuntimeError(f"The TLS Root CA certificate was not found: {ca_file}")
    return str(ca_file)


@dataclass(frozen=True)
class BankAccountResult:
    """Report the outcome of adding a settlement bank account."""

    success: bool
    message: str
    account: MerchantBankAccount | None = None


def _cipher() -> Fernet:
    """Load the configured Fernet cipher for settlement account encryption."""

    raw_key = os.getenv("BANK_ACCOUNT_VAULT_KEY", "").encode("ascii")
    if not raw_key:
        raise RuntimeError("BANK_ACCOUNT_VAULT_KEY is not configured.")
    try:
        return Fernet(raw_key)
    except (TypeError, ValueError) as exc:
        raise RuntimeError("BANK_ACCOUNT_VAULT_KEY must be a Fernet-compatible key.") from exc


def _fingerprint(bank_code: str, account_number: str) -> str:
    """Compute a keyed fingerprint for a bank and account number."""

    secret = os.getenv("BANK_ACCOUNT_FINGERPRINT_KEY", "").encode("utf-8")
    if not secret:
        raise RuntimeError("BANK_ACCOUNT_FINGERPRINT_KEY is not configured.")
    return hmac.new(
        secret, f"{bank_code}|{account_number}".encode("utf-8"), hashlib.sha256
    ).hexdigest()


def _canonical_signature(body: dict, secret: str) -> str:
    """Sign a consistently serialized network response body."""

    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hmac.new(secret.encode(), encoded.encode(), hashlib.sha256).hexdigest()


def _verify_with_network(
    *, bank_code: str, account_number: str, account_holder_name: str
) -> tuple[bool, str | None]:
    """Verify the account through the card network and check the signed response."""

    url = os.getenv("CARD_NETWORK_API_URL", "").rstrip("/")
    api_key = os.getenv("CARD_NETWORK_API_KEY", "")
    signing_key = os.getenv("CARD_NETWORK_SIGNING_KEY", "")
    if not url or not api_key or not signing_key:
        raise RuntimeError("The card network connection is not configured.")
    try:
        response = requests.post(
            f"{url}/accounts/verify",
            headers={"X-Card-Network-Api-Key": api_key},
            json={
                "bank_code": bank_code,
                "account_number": account_number,
                "account_holder_name": account_holder_name,
            },
            timeout=(3, 10),
            allow_redirects=False,
            verify=tls_verify_for(url),
        )
    except requests.RequestException as exc:
        raise RuntimeError("Account verification is temporarily unavailable.") from exc
    if response.status_code != 200:
        raise RuntimeError("The bank could not verify this account right now.")
    try:
        body = response.json()
    except ValueError as exc:
        raise RuntimeError("The network returned an unreadable verification result.") from exc
    if not isinstance(body, dict) or type(body.get("verified")) is not bool:
        raise RuntimeError("The network returned an invalid verification result.")

    supplied_signature = body.pop("signature", None)
    if not isinstance(supplied_signature, str):
        raise RuntimeError("The network verification result was not signed.")
    expected = _canonical_signature(body, signing_key)
    if not hmac.compare_digest(expected.encode(), supplied_signature.encode()):
        raise RuntimeError("The network verification result failed its integrity check.")
    if body.get("bank_code") != bank_code:
        raise RuntimeError("The network verification result was for another bank.")
    currency = body.get("currency")
    if currency is not None and not re.fullmatch(r"[A-Z]{3}", str(currency)):
        raise RuntimeError("The network returned an invalid account currency.")
    return body["verified"], currency


def list_bank_accounts(merchant_id: int) -> list[MerchantBankAccount]:
    """List a merchant's settlement accounts with defaults first."""

    try:
        return list(
            db.session.scalars(
                select(MerchantBankAccount)
                .where(MerchantBankAccount.merchant_id == merchant_id)
                .order_by(
                    MerchantBankAccount.is_default.desc(),
                    MerchantBankAccount.merchant_bank_account_id.desc(),
                )
            )
        )
    except SQLAlchemyError:
        db.session.rollback()
        return []


def has_verified_bank_account(merchant_id: int) -> bool:
    """Check whether the merchant has a verified default settlement account."""
    try:
        return MerchantBankAccount.find_verified_default(merchant_id) is not None
    except SQLAlchemyError:
        db.session.rollback()
        return False


def add_bank_account(
    merchant_id: int,
    *,
    bank_code: str,
    account_number: str,
    account_holder_name: str,
    ip_address: str | None = None,
) -> BankAccountResult:
    """Verify an account with its bank and make it the settlement default."""
    bank_code = (bank_code or "").strip().upper()
    account_number = (account_number or "").strip().upper()
    account_holder_name = " ".join((account_holder_name or "").split())
    if bank_code not in SUPPORTED_BANKS:
        return BankAccountResult(False, "Select a supported simulated bank.")
    if not re.fullmatch(r"[A-Z0-9-]{4,34}", account_number):
        return BankAccountResult(False, "Enter a valid bank account number.")
    if not 2 <= len(account_holder_name) <= 150:
        return BankAccountResult(False, "Enter the account holder name shown by the bank.")

    try:
        verified, currency = _verify_with_network(
            bank_code=bank_code,
            account_number=account_number,
            account_holder_name=account_holder_name,
        )
        if not verified:
            return BankAccountResult(
                False, "The bank could not match an active account to those details."
            )

        merchant = db.session.execute(
            select(Merchant)
            .where(Merchant.user_id == merchant_id)
            .with_for_update()
        ).scalar_one_or_none()
        if merchant is None:
            db.session.rollback()
            return BankAccountResult(False, "Merchant account could not be found.")

        fingerprint = _fingerprint(bank_code, account_number)
        existing = db.session.scalar(
            select(MerchantBankAccount).where(
                MerchantBankAccount.merchant_id == merchant_id,
                MerchantBankAccount.bank_code == bank_code,
                MerchantBankAccount.account_number_fingerprint == fingerprint,
            )
        )
        db.session.execute(
            update(MerchantBankAccount)
            .where(MerchantBankAccount.merchant_id == merchant_id)
            .values(status="disabled", is_default=False)
        )
        now = datetime.now(UTC).replace(tzinfo=None)
        if existing is None:
            existing = MerchantBankAccount(
                merchant_id=merchant_id,
                bank_code=bank_code,
                encrypted_account_number=_cipher()
                .encrypt(account_number.encode("ascii"))
                .decode("ascii"),
                account_number_fingerprint=fingerprint,
                last_four=account_number[-4:],
                account_holder_name=account_holder_name,
                currency=currency or "SGD",
                status="verified",
                is_default=True,
                verified_at=now,
            )
            db.session.add(existing)
        else:
            existing.encrypted_account_number = (
                _cipher().encrypt(account_number.encode("ascii")).decode("ascii")
            )
            existing.account_holder_name = account_holder_name
            existing.currency = currency or "SGD"
            existing.status = "verified"
            existing.is_default = True
            existing.verified_at = now
        db.session.flush()
        account_id = existing.merchant_bank_account_id
        db.session.commit()
        record_audit_log(
            action="merchant_bank_account.verified",
            entity_type="merchant_bank_account",
            actor_id=merchant_id,
            target_id=merchant_id,
            entity_id=account_id,
            ip_address=ip_address,
            metadata={"bank_code": bank_code, "last_four": account_number[-4:]},
        )
        return BankAccountResult(
            True, "Settlement bank account verified and saved.", existing
        )
    except (RuntimeError, SQLAlchemyError, IntegrityError) as exc:
        db.session.rollback()
        if isinstance(exc, RuntimeError):
            return BankAccountResult(False, str(exc))
        return BankAccountResult(False, "The settlement account could not be saved.")
