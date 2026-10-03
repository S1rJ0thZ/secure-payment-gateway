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
    SimulatedBankCustomer,
)


_REF_RE = re.compile(r"^[A-Za-z0-9\-_]{6,64}$")
_MAX_AMOUNT = Decimal("999999.99")


# Data return types
@dataclass(frozen=True)
class AuthorisationResult:
    """Outcome of a simulated bank authorisation attempt."""

    success: bool
    message: str
    decision: str | None = None
    decline_reason: str | None = None
    authorisation_id: int | None = None
    signature: str | None = None


@dataclass(frozen=True)
class AccountVerificationResult:
    """Minimal result returned when a trusted service verifies an account."""

    success: bool
    message: str
    verified: bool = False
    account_status: str | None = None
    currency: str | None = None



# SIGNINATURE METHODS
# Sign the key
class Signature:
    @staticmethod
    def _signing_key() -> bytes:
        """Return the shared secret used to sign authorisation responses."""
        # Check if the bank's key exists (To be used for signing payloads)
        secret = os.getenv("BANK_SIGNING_KEY") or os.getenv("SECRET_KEY")

        # Check if a value has been assigned (if not raise error)
        if not secret:
            raise RuntimeError(
                "BANK_SIGNING_KEY is not set. Copy .env.example to .env and add a "
                "signing key for the simulated bank service."
            )

        # Return bytes object of the key
        return secret.encode("utf-8")


    # Callable methods
    @staticmethod
    def sign_authorisation(**kwargs) -> str:
        """Produce an HMAC-SHA256 signature over the authorisation result.

        VeloraGate re-computes this signature on receipt to confirm the response
        was not altered in transit.
        """
        # Concat the authorisation result values with '|'
        payload = "|".join([values for values in kwargs.values()])

        # Create payload signature (Sent to & verified by Card Network)
        return hmac.new(Signature._signing_key(), payload.encode("utf-8"), hashlib.sha256).hexdigest()


    # Verify card network's payload signature
    @staticmethod
    def verify_signature(
        *, transaction_ref: str, amount: Decimal, currency: str, decision: str, signature: str
    ) -> bool:
        """Confirm a signature matches the authorisation values it covers."""
        # Sign the payload
        expected = Signature.sign_authorisation(
            transaction_ref=transaction_ref,
            amount=format(amount, '.2f'),
            currency=currency,
            decision=decision,
        )

        # Compare the payload's signature
        return hmac.compare_digest(expected, signature)





# AUTH API REQUEST
# Verify the api key used in the request + Return own bank record (Huhhh)
def authenticate_client(bank_code: str, api_key: str) -> SimulatedBank | None:
    """Return the simulated bank matching the supplied credentials."""
    # Check if any of the fields are empty
    if not bank_code or not api_key:
        return None

    # Retreive the record that has the same bank code (Logically might make more sense to refactor)
    try:
        bank = db.session.execute(
            select(SimulatedBank).where(SimulatedBank.bank_code == bank_code.strip())
        ).scalar_one_or_none()
    except SQLAlchemyError:
        db.session.rollback()
        return None

    # No bank found OR inactive status
    if bank is None or bank.status != "active":
        return None

    # Verify / Compare API key hash
    try:
        if not check_password_hash(bank.api_key_hash, api_key):
            return None
    except (TypeError, ValueError):
        return None

    return bank


# Check account
def verify_account(account_number: str, account_holder_name: str) -> AccountVerificationResult:
    """Confirm that an account exists, is active, and belongs to the named holder.

    The response deliberately excludes balances and customer profile data.
    """
    if not isinstance(account_number, str) or not isinstance(account_holder_name, str):
        return AccountVerificationResult(False, "Account details must be strings.")

    account_number = account_number.strip().upper()
    account_holder_name = " ".join(account_holder_name.split())
    if not re.fullmatch(r"[A-Z0-9-]{4,34}", account_number):
        return AccountVerificationResult(False, "A valid account number is required.")
    if not 2 <= len(account_holder_name) <= 150:
        return AccountVerificationResult(False, "A valid account holder name is required.")

    try:
        row = db.session.execute(
            select(SimulatedBankAccount, SimulatedBankCustomer)
            .join(
                SimulatedBankCustomer,
                SimulatedBankCustomer.customer_id == SimulatedBankAccount.customer_id,
            )
            .where(SimulatedBankAccount.account_number == account_number)
        ).one_or_none()
    except SQLAlchemyError:
        db.session.rollback()
        return AccountVerificationResult(False, "Account verification is temporarily unavailable.")

    generic_failure = AccountVerificationResult(
        True, "The account details could not be verified.", verified=False
    )
    if row is None:
        return generic_failure

    account, customer = row
    normalised_saved_name = " ".join(customer.full_name.split()).casefold()
    if not hmac.compare_digest(
        normalised_saved_name.encode("utf-8"), account_holder_name.casefold().encode("utf-8")
    ):
        return generic_failure
    if account.status != "active" or customer.status != "active":
        return AccountVerificationResult(
            True,
            "The account is not active.",
            verified=False,
            account_status=account.status,
            currency=account.currency,
        )
    return AccountVerificationResult(
        True,
        "Account verified.",
        verified=True,
        account_status=account.status,
        currency=account.currency,
    )


def _parse_amount(raw_amount) -> Decimal | None:
    try:
        amount = Decimal(str(raw_amount))
        if not amount.is_finite() or abs(amount) > _MAX_AMOUNT:
            return None
        rounded = amount.quantize(Decimal("0.01"))
        return rounded if amount == rounded else None
    except (InvalidOperation, TypeError, ValueError):
        return None


def _find_account_for_payment_identifier(
    payment_identifier: str,
) -> SimulatedBankAccount | None:
    """Find an issuer account using a legacy account number or a hashed demo PAN.

    The account-number path keeps the bank's direct unit tests backwards
    compatible. Card-to-account matching happens inside the issuing bank;
    its database stores only a salted hash of each demo card number.
    """
    account = db.session.execute(
        select(SimulatedBankAccount)
        .where(SimulatedBankAccount.account_number == payment_identifier)
        .with_for_update()
    ).scalar_one_or_none()
    if account is not None:
        return account

    accounts = db.session.execute(
        select(SimulatedBankAccount).with_for_update()
    ).scalars()
    for candidate in accounts:
        if candidate.card_number_hash and check_password_hash(
            candidate.card_number_hash, payment_identifier
        ):
            return candidate
    return None



class Authorisation:
    # Find Bank Authorisation record using Idempotent key
    @staticmethod
    def _existing_authorisation(idempotency_key: str) -> BankAuthorisation | None:
        '''Authorisations idempotency check'''
        return db.session.execute(
            select(BankAuthorisation).where(
                BankAuthorisation.idempotency_key == idempotency_key
            )
        ).scalar_one_or_none()


    # Record authorisation in DB table
    @staticmethod
    def _record_decision(
        *,
        account: SimulatedBankAccount | None,
        transaction_ref: str,
        idempotency_key: str,
        amount: Decimal,
        currency: str,
        decision: str,
        decline_reason: str | None,
    ) -> BankAuthorisation:
        """Persist an authorisation decision together with its signature."""
        # Sign the authorisation payload
        signature = Signature.sign_authorisation(
            transaction_ref=transaction_ref,
            amount=format(amount, '.2f'),
            currency=currency,
            decision=decision,
        )

        # Insert the record into staging
        record = BankAuthorisation(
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


    # Authorise transaction (approve / decline)
    @staticmethod
    def authorise_payment(
        *,
        bank: SimulatedBank,
        card_number: str,
        transaction_ref: str,
        idempotency_key: str,
        raw_amount,
        currency: str = "SGD",
    ) -> AuthorisationResult:
        """Decide whether a simulated bank approves or declines a payment.

        Check the current account status and balance, then persist a signed
        authorisation decision. This simulation does not debit or reserve funds;
        moving funds requires a separate settlement operation.
        """
        # Check if (card number, transaction_ref, idempotency_key) are not strings
        if any(not isinstance(value, str) for value in
            (card_number, transaction_ref, idempotency_key, currency)):
            return AuthorisationResult(False, "Payment identifiers and currency must be strings.")

        # Format the string data
        transaction_ref = (transaction_ref or "").strip()
        idempotency_key = (idempotency_key or "").strip()
        card_number = (card_number or "").strip()
        currency = (currency or "SGD").strip().upper()

        if not _REF_RE.fullmatch(transaction_ref):
            return AuthorisationResult(False, "A valid transaction reference is required.")
        if not _REF_RE.fullmatch(idempotency_key):
            return AuthorisationResult(False, "A valid idempotency key is required.")
        if not re.fullmatch(r"[A-Z]{3}", currency):
            return AuthorisationResult(False, "Currency must be a three letter code.")

        # Format the amount
        amount = _parse_amount(raw_amount)
        if amount is None:
            return AuthorisationResult(False, "Amount must be a value with at most two decimal places.")
        if amount <= 0:
            return AuthorisationResult(False, "Amount must be greater than zero.")
        if amount > _MAX_AMOUNT:
            return AuthorisationResult(False, "Amount exceeds the maximum supported value.")

        try:
            # Replaying the same idempotency key returns the original decision
            # rather than creating another authorisation record.
            if replay := Authorisation._existing_authorisation(idempotency_key):          # := (Walrus operator)  --> Assign and then check within a single 'if' statement    Eg. if (var := value) > 10 ...
                return AuthorisationResult(
                    True,
                    "Authorisation already processed.",
                    decision=replay.decision,
                    decline_reason=replay.decline_reason,
                    authorisation_id=replay.authorisation_id,
                    signature=replay.signature,
                )

            # Validate account
            # Find a unique account linked to the card
            account = _find_account_for_payment_identifier(card_number)

            if account is None:
                record = Authorisation._record_decision(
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


            # INSERT A RESERVE AMOUNT FUNCTION CALL HERE
            #   * Ignore currency, we can always do currency conversion

            # APPROVE / DECLINE the transaction
            decline_reason: str | None = None
            if account.status != "active":
                decline_reason = "account_not_active"
            elif account.currency != currency:
                decline_reason = "currency_mismatch"
            elif account.balance < amount:
                decline_reason = "insufficient_funds"

            decision = "declined" if decline_reason else "approved"

            # Record the authorisation
            record = Authorisation._record_decision(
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

        # Handle Table constraints
        except IntegrityError:
            # A concurrent request committed the same idempotency key first.
            db.session.rollback()
            if replay := Authorisation._existing_authorisation(idempotency_key):
                return AuthorisationResult(
                    True,
                    "Authorisation already processed.",
                    decision=replay.decision,
                    decline_reason=replay.decline_reason,
                    authorisation_id=replay.authorisation_id,
                    signature=replay.signature,
                )
            return AuthorisationResult(False, "Authorisation could not be recorded. Please try again.")

        # Handle DB errors
        except SQLAlchemyError:
            db.session.rollback()
            return AuthorisationResult(
                False, "Bank authorisation is temporarily unavailable. Please try again."
            )


    # Look up bank_authorisations table for specific transaction (transaction_ref)
    @staticmethod
    def lookup_authorisation(transaction_ref: str) -> BankAuthorisation | None:
        """Return the most recent authorisation recorded for a transaction."""
        transaction_ref = (transaction_ref or "").strip()
        if not _REF_RE.fullmatch(transaction_ref):
            return None

        # Return authorisation based on transaction_ref
        try:
            return db.session.execute(
                select(BankAuthorisation)
                .where(BankAuthorisation.transaction_ref == transaction_ref)
                .order_by(BankAuthorisation.authorisation_id.desc())
            ).scalars().first()
        except SQLAlchemyError:
            db.session.rollback()
            return None


    # Reserve funds (Used when authorisation is complete)
    #   * Maybe store a new column of reserved funds
    @staticmethod
    def reserve_funds():
        pass




# Settlement operations use a separate bank-local transaction module.
from control.settlement_control import (
    SettlementResult,
    debit_account,
    credit_account,
    reverse_debit,
    lookup_operation,
)
