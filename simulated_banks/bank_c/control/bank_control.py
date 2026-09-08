"""Business logic for the simulated bank authorisation service.

This module is deliberately free of HTTP concerns so the same authorisation
rules can be exercised directly from tests as well as from the API boundary.
"""

import hashlib
import hmac
import os
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from werkzeug.security import check_password_hash

from database import db
from entity.simulated_bank import (
    BankAuthorisation,
    SimulatedBank,
    SimulatedBankAccount,
)


_REF_RE = re.compile(r"^[A-Za-z0-9\-_]{6,64}$")
_MAX_AMOUNT = Decimal("999999.99")


@dataclass(frozen=True)
class AuthorisationResult:
    """Outcome of a simulated bank authorisation attempt."""

    success: bool
    message: str
    decision: str | None = None
    decline_reason: str | None = None
    authorisation_id: int | None = None
    signature: str | None = None


def _signing_key() -> bytes:
    """Return the shared secret used to sign authorisation responses."""
    secret = os.getenv("BANK_SIGNING_KEY") or os.getenv("SECRET_KEY")
    if not secret:
        raise RuntimeError(
            "BANK_SIGNING_KEY is not set. Copy .env.example to .env and add a "
            "signing key for the simulated bank service."
        )
    return secret.encode("utf-8")


def sign_authorisation(
    *, transaction_ref: str, amount: Decimal, currency: str, decision: str
) -> str:
    """Produce an HMAC-SHA256 signature over the authorisation result.

    VeloraGate re-computes this signature on receipt to confirm the response
    was not altered in transit.
    """
    payload = f"{transaction_ref}|{amount}|{currency}|{decision}"
    return hmac.new(_signing_key(), payload.encode("utf-8"), hashlib.sha256).hexdigest()


def verify_signature(
    *, transaction_ref: str, amount: Decimal, currency: str, decision: str, signature: str
) -> bool:
    """Confirm a signature matches the authorisation values it covers."""
    expected = sign_authorisation(
        transaction_ref=transaction_ref,
        amount=amount,
        currency=currency,
        decision=decision,
    )
    return hmac.compare_digest(expected, signature)


def authenticate_bank(bank_code: str, api_key: str) -> SimulatedBank | None:
    """Return the simulated bank matching the supplied credentials."""
    if not bank_code or not api_key:
        return None

    try:
        bank = db.session.execute(
            select(SimulatedBank).where(SimulatedBank.bank_code == bank_code.strip())
        ).scalar_one_or_none()
    except SQLAlchemyError:
        db.session.rollback()
        return None

    if bank is None or bank.status != "active":
        return None

    try:
        if not check_password_hash(bank.api_key_hash, api_key):
            return None
    except (TypeError, ValueError):
        return None

    return bank


def _parse_amount(raw_amount) -> Decimal | None:
    try:
        amount = Decimal(str(raw_amount))
    except (InvalidOperation, TypeError, ValueError):
        return None
    if amount != amount.quantize(Decimal("0.01")):
        return None
    return amount


def _existing_authorisation(idempotency_key: str) -> BankAuthorisation | None:
    return db.session.execute(
        select(BankAuthorisation).where(
            BankAuthorisation.idempotency_key == idempotency_key
        )
    ).scalar_one_or_none()


def _record_decision(
    *,
    bank: SimulatedBank,
    account: SimulatedBankAccount | None,
    transaction_ref: str,
    idempotency_key: str,
    amount: Decimal,
    currency: str,
    decision: str,
    decline_reason: str | None,
) -> BankAuthorisation:
    """Persist an authorisation decision together with its signature."""
    signature = sign_authorisation(
        transaction_ref=transaction_ref,
        amount=amount,
        currency=currency,
        decision=decision,
    )
    record = BankAuthorisation(
        bank_id=bank.bank_id,
        account_id=account.account_id if account else None,
        transaction_ref=transaction_ref,
        idempotency_key=idempotency_key,
        amount=amount,
        currency=currency,
        decision=decision,
        decline_reason=decline_reason,
        signature=signature,
    )
    db.session.add(record)
    return record


def authorise_payment(
    *,
    bank: SimulatedBank,
    account_number: str,
    transaction_ref: str,
    idempotency_key: str,
    raw_amount,
    currency: str = "SGD",
) -> AuthorisationResult:
    """Decide whether a simulated bank approves or declines a payment.

    Debiting the account and writing the authorisation record happen in a
    single database transaction, so a failure part way through cannot leave a
    balance reduced without a matching authorisation record.
    """
    transaction_ref = (transaction_ref or "").strip()
    idempotency_key = (idempotency_key or "").strip()
    account_number = (account_number or "").strip()
    currency = (currency or "SGD").strip().upper()

    if not _REF_RE.fullmatch(transaction_ref):
        return AuthorisationResult(False, "A valid transaction reference is required.")
    if not _REF_RE.fullmatch(idempotency_key):
        return AuthorisationResult(False, "A valid idempotency key is required.")
    if len(currency) != 3:
        return AuthorisationResult(False, "Currency must be a three letter code.")

    amount = _parse_amount(raw_amount)
    if amount is None:
        return AuthorisationResult(False, "Amount must be a value with at most two decimal places.")
    if amount <= 0:
        return AuthorisationResult(False, "Amount must be greater than zero.")
    if amount > _MAX_AMOUNT:
        return AuthorisationResult(False, "Amount exceeds the maximum supported value.")

    try:
        # Replaying the same idempotency key returns the original decision
        # rather than debiting the account a second time.
        if replay := _existing_authorisation(idempotency_key):
            return AuthorisationResult(
                True,
                "Authorisation already processed.",
                decision=replay.decision,
                decline_reason=replay.decline_reason,
                authorisation_id=replay.authorisation_id,
                signature=replay.signature,
            )

        account = db.session.execute(
            select(SimulatedBankAccount)
            .where(
                SimulatedBankAccount.account_number == account_number,
                SimulatedBankAccount.bank_id == bank.bank_id,
            )
            .with_for_update()
        ).scalar_one_or_none()

        if account is None:
            record = _record_decision(
                bank=bank,
                account=None,
                transaction_ref=transaction_ref,
                idempotency_key=idempotency_key,
                amount=amount,
                currency=currency,
                decision="declined",
                decline_reason="account_not_found",
            )
            db.session.commit()
            return AuthorisationResult(
                True,
                "Payment declined.",
                decision="declined",
                decline_reason="account_not_found",
                authorisation_id=record.authorisation_id,
                signature=record.signature,
            )

        decline_reason: str | None = None
        if account.status != "active":
            decline_reason = "account_not_active"
        elif account.currency != currency:
            decline_reason = "currency_mismatch"
        elif account.balance < amount:
            decline_reason = "insufficient_funds"

        decision = "declined" if decline_reason else "approved"
        if decision == "approved":
            account.balance = account.balance - amount

        record = _record_decision(
            bank=bank,
            account=account,
            transaction_ref=transaction_ref,
            idempotency_key=idempotency_key,
            amount=amount,
            currency=currency,
            decision=decision,
            decline_reason=decline_reason,
        )
        db.session.commit()

        return AuthorisationResult(
            True,
            "Payment approved." if decision == "approved" else "Payment declined.",
            decision=decision,
            decline_reason=decline_reason,
            authorisation_id=record.authorisation_id,
            signature=record.signature,
        )
    except IntegrityError:
        # A concurrent request committed the same idempotency key first.
        db.session.rollback()
        if replay := _existing_authorisation(idempotency_key):
            return AuthorisationResult(
                True,
                "Authorisation already processed.",
                decision=replay.decision,
                decline_reason=replay.decline_reason,
                authorisation_id=replay.authorisation_id,
                signature=replay.signature,
            )
        return AuthorisationResult(False, "Authorisation could not be recorded. Please try again.")
    except SQLAlchemyError:
        db.session.rollback()
        return AuthorisationResult(
            False, "Bank authorisation is temporarily unavailable. Please try again."
        )


def lookup_authorisation(transaction_ref: str) -> BankAuthorisation | None:
    """Return the most recent authorisation recorded for a transaction."""
    transaction_ref = (transaction_ref or "").strip()
    if not _REF_RE.fullmatch(transaction_ref):
        return None

    try:
        return db.session.execute(
            select(BankAuthorisation)
            .where(BankAuthorisation.transaction_ref == transaction_ref)
            .order_by(BankAuthorisation.authorisation_id.desc())
        ).scalars().first()
    except SQLAlchemyError:
        db.session.rollback()
        return None
