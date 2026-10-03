# Payment control
#
# File name: payment_control.py

"""Payment validation, card vaulting, and simulated card authorisation.

Fraud evaluation is deliberately not invoked here. It is a later pipeline stage,
not a prerequisite for the mid-project payment demonstration.
"""

import hashlib
import hmac
import os
import secrets
import base64
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

# from cryptography.fernet import Fernet, InvalidToken
from control.encryption import CardVaultEncryption
from cryptography.exceptions import InvalidTag
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from control.bank_client import CardNetworkResponse, request_payment, resume_payment
from control.merchant_bank_account_control import _cipher

from database import db
from entity.customer_card_vault import CustomerCardVault
from entity.payment_method import PaymentMethod
from entity.transaction import Transaction
from entity.merchant_bank_account import MerchantBankAccount



# Payment result datatype
#   @dataclass(frozen=True) --> Immutable datatype
@dataclass(frozen=True)
class PaymentResult:
    success: bool
    status: str
    message: str
    transaction: Transaction | None = None


def _record_network_result(transaction: Transaction, response: CardNetworkResponse) -> PaymentResult:
    """Map signed network decisions to the gateway's durable payment fields."""
    if not response.success:
        transaction.status = "unknown"
        transaction.settlement_status = "pending"
        transaction.failure_code = "network_unavailable"
        message = "We could not confirm the network result. Check this payment before retrying."
    elif response.payment_status == "approved" and response.settlement_status == "settled":
        transaction.status = "approved"
        transaction.settlement_status = "settled"
        transaction.settled_at = datetime.now(UTC).replace(tzinfo=None)
        transaction.failure_code = None
        transaction.settlement_failure_code = None
        message = "Payment settled."
    elif response.payment_status == "declined":
        transaction.status = "declined"
        transaction.settlement_status = response.settlement_status or "failed"
        transaction.failure_code = (response.decline_reason or response.settlement_failure_code or "declined")[:100]
        transaction.settlement_failure_code = response.settlement_failure_code
        message = "Payment declined."
    else:
        transaction.status = "unknown"
        transaction.settlement_status = "pending"
        transaction.failure_code = None
        message = "Payment is pending reconciliation."

    if response.success:
        transaction.settlement_ref = response.settlement_ref
        transaction.bank_authorisation_ref = (
            f"{response.bank_code}:{response.authorisation_id}"
            if response.bank_code and response.authorisation_id is not None else None
        )
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        return PaymentResult(False, "unknown", "The network replied, but the gateway could not record the result.")
    return PaymentResult(transaction.status == "approved", transaction.status, message, transaction)




# Private Helper Methods

# Ensure only digits are in the input card number
def _digits(value: str | None) -> str:
    # Join the elements in a string with no chars in between    --> "".join(iterable)
    #   * If character is a digit 
    return "".join(character for character in (value or "") if character.isdigit())


# Luhn algorithm validator
def _luhn_is_valid(pan: str) -> bool:
    # If length of PAN not between 13 and 19    --> Return false (invalid luhn number)
    if not 13 <= len(pan) <= 19:
        return False
    
    total = 0
    # Enumerate each chracter
    for position, character in enumerate(reversed(pan)):
        digit = int(character)
        if position % 2:
            digit *= 2
            digit -= 9 if digit > 9 else 0      # If digit is double digit  --> minus 9,    if digit is single digit    --> don't minus

        # Sum all digits
        total += digit
    
    return total % 10 == 0  # Must be able to perfectly divide by 10 (no remainder) for card to be valid




# Encryption / Decryption and Hashing
# Load key and initialize cryptography class object
def _vault_cipher() -> CardVaultEncryption:
    # Get key from .env file and decode from base64 (ascii safe) format to raw bytes
    key = os.getenv("CARD_VAULT_KEY", "").strip()

    if not key:
        raise RuntimeError("CARD_VAULT_KEY is not configured.")

    try:
        # Base64 decode the key
        raw_key_bytes = base64.b64decode(key)
    
        return CardVaultEncryption(raw_key_bytes)  # Initialize class with key inside
    
    except (ValueError, TypeError) as exc:
        raise RuntimeError("CARD_VAULT_KEY must be a valid 32-byte key.") from exc          # Handle exception properly later


# Create a fingerprint for the pan
def _pan_fingerprint(pan: str) -> str:
    secret = os.getenv("CARD_VAULT_FINGERPRINT_KEY", "").encode("utf-8")
    if not secret:
        raise RuntimeError("CARD_VAULT_FINGERPRINT_KEY is not configured.")
    return hmac.new(secret, pan.encode("ascii"), hashlib.sha256).hexdigest()


# Check card expiry 
def _vault_card_is_expired(record: CustomerCardVault) -> bool:
    now = datetime.now(UTC)
    return (record.exp_year, record.exp_month) < (now.year, now.month)




# Callable Functions / Methods
# - Card Validation
#   * validate_card_payload()
#   * card_brand()
# 
# - Card Encryption / Decryption
#   * vault_card()
#   * decrypt_vaulted_card()
#   * list_active_vault_cards()
#   * get_active_vault_card()
#   * disable_vault_card()
#   * active_card_method()
#
# - Payment Authorisation
#   * authorise_card_payment()
#   * authorise_vaulted_card_payment()


# Card Validation

# Validate the card payload
def validate_card_payload(
    *, card_number: str | None, exp_month: str | int | None, exp_year: str | int | None, cvc: str | None
) -> tuple[bool, str, dict[str, int | str] | None]:
    """
    Validate syntax only. CVC is never persisted or returned.
    
    Return: (validity, error_message, card_details_dict)
    """
    # Define variables
    pan = _digits(card_number)      # Ensure card is all numbers

    cvc_digits = (cvc or "").strip()    # Remove whitespaces in cvc

    try:
        month = int(str(exp_month))     # Convert month string to integer
        year = int(str(exp_year))       # Convert year string to integer
        # Ensure year can accept double digit input as well 
        if year < 100:
            year += 2000
    except (TypeError, ValueError):
        return False, "Enter a valid expiry date.", None

    today = datetime.now(UTC)       # Get today's date

    # Check luhn algorithm for valid card number
    if not _luhn_is_valid(pan):
        return False, "Enter a valid card number.", None

    # Check the expiry
    if not 1 <= month <= 12 or (year, month) < (today.year, today.month):
        return False, "Enter a card that has not expired.", None

    # Check the length of the cvc
    if not cvc_digits.isdigit() or len(cvc_digits) not in {3, 4}:       # {} here creates a set NOT a dictionary
        return False, "Enter a valid security code.", None
    
    return True, "", {"pan": pan, "month": month, "year": year}


# Find card network provider
def card_brand(pan: str) -> str:
    # If card starts with 4 --> Visa
    if pan.startswith("4"):
        return "visa"

    # If card length > 2 and first 2 digits between 51 and 55   --> Master
    if len(pan) >= 2 and 51 <= int(pan[:2]) <= 55:
        return "mastercard"

    # If card starts with 34 or 37  --> Amex
    if pan.startswith(("34", "37")):
        return "amex"
    
    return "card"




# Card Encryption / Decryption

# Vault the card
def vault_card(
    *, customer_id: int, pan: str, exp_month: int, exp_year: int
) -> CustomerCardVault:
    """Create or refresh a customer-owned card token without retaining CVC."""
    # Check if card already exists
    fingerprint = _pan_fingerprint(pan)
    existing = db.session.scalar(
        select(CustomerCardVault).where(
            CustomerCardVault.customer_id == customer_id,
            CustomerCardVault.pan_fingerprint == fingerprint,
        )
    )

    # Return existing card if it already exists
    if existing:
        existing.exp_month = exp_month
        existing.exp_year = exp_year
        existing.status = "active"
        return existing

    # Create new card record
    record = CustomerCardVault(
        token_id=f"card_{secrets.token_urlsafe(24)}",
        customer_id=customer_id,
        encrypted_pan=_vault_cipher().encrypt_pan(pan),     # Encrypt and store the PAN
        pan_fingerprint=fingerprint,
        card_network=card_brand(pan),
        last_four_digits=pan[-4:],
        exp_month=exp_month,
        exp_year=exp_year,
        status="active",
    )
    db.session.add(record)

    return record


# Decrypt PAN (from vault)
def decrypt_vaulted_pan(record: CustomerCardVault) -> str:
    try:
        # Steps:
        #   1) Check the validity of the Galois Tag
        #   2) Decrypt to retrieve the PAN
        return _vault_cipher().decrypt_pan(record.encrypted_pan)
    
    except (InvalidTag, UnicodeDecodeError) as exc:
        raise RuntimeError("The stored payment method cannot be decrypted.") from exc


# List all active cards
def list_active_vault_cards(customer_id: int) -> list[CustomerCardVault]:
    """Return only usable saved cards for the authenticated customer."""
    records = list(
        db.session.scalars(
            select(CustomerCardVault)
            .where(
                CustomerCardVault.customer_id == customer_id,
                CustomerCardVault.status == "active",
            )
            .order_by(CustomerCardVault.created_at.desc())
        )
    )
    return [record for record in records if not _vault_card_is_expired(record)]


# Retrieve active card from the vault
def get_active_vault_card(
    *, customer_id: int, token_id: str | None
) -> CustomerCardVault | None:
    """Resolve an opaque card token while enforcing customer ownership."""
    # Check token exists and is of length 64 bytes
    if not token_id or len(token_id) > 64:
        return None
    
    record = db.session.scalar(
        select(CustomerCardVault).where(
            CustomerCardVault.token_id == token_id,
            CustomerCardVault.customer_id == customer_id,
            CustomerCardVault.status == "active",
        )
    )
    if record is None or _vault_card_is_expired(record):
        return None
    return record


# Disable a vaulted card
def disable_vault_card(*, customer_id: int, token_id: str) -> bool:
    """Disable a saved card owned by this customer without deleting its record."""
    record = get_active_vault_card(customer_id=customer_id, token_id=token_id)
    if record is None:
        return False
    record.status = "disabled"
    try:
        db.session.commit()
        return True
    except SQLAlchemyError:
        db.session.rollback()
        return False


# Get active card method (Check if the card payments are enabled)
def active_card_method() -> PaymentMethod | None:
    return db.session.scalar(
        select(PaymentMethod)
        .where(
            PaymentMethod.method_type == "credit_card",
            PaymentMethod.is_active.is_(True),
        )
        .order_by(PaymentMethod.method_id.asc())
    )




# Payment Authorisation

# Send authorisation request to the bank (with plaintext PAN)
def process_card_payment(
    *, transaction: Transaction, customer_id: int, pan: str, payment_method: PaymentMethod
) -> PaymentResult:
    """Persist processing before contacting the bank, then record its decision."""
    # Check if status is still pending
    if transaction.status not in {"pending", "unknown"}:
        return PaymentResult(
            False,
            transaction.status,
            "This payment is no longer awaiting confirmation.",
            transaction,
        )
    if transaction.customer_id is not None and transaction.customer_id != customer_id:
        return PaymentResult(False, transaction.status, "This payment belongs to another customer.", transaction)

    # Keep the original receiving account on retries, even if the merchant's
    # default changes while the network is resolving an uncertain result.
    if transaction.merchant_bank_account_id is not None:
        merchant_bank = db.session.get(MerchantBankAccount, transaction.merchant_bank_account_id)
        if merchant_bank is not None and merchant_bank.merchant_id != transaction.merchant_id:
            merchant_bank = None
    else:
        merchant_bank = db.session.scalar(
            select(MerchantBankAccount).where(
                MerchantBankAccount.merchant_id == transaction.merchant_id,
                MerchantBankAccount.status == "verified",
                MerchantBankAccount.is_default.is_(True),
            ).order_by(MerchantBankAccount.merchant_bank_account_id.desc())
        )
    if merchant_bank is None:
        transaction.status = "blocked"
        transaction.failure_code = "merchant_account_unavailable"
        try:
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
        return PaymentResult(False, "blocked", "The merchant has no verified settlement account.", transaction)
    transaction.merchant_bank_account_id = merchant_bank.merchant_bank_account_id
    transaction.customer_id = customer_id
    transaction.payment_method_id = payment_method.method_id
    transaction.status = "processing"
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        return PaymentResult(False, "unknown", "The payment could not be started. Please try again.")

    merchant_account_number = _cipher().decrypt(merchant_bank.encrypted_account_number.encode("ascii")).decode('ascii')

    # Request the bank (card issuer) for authorisation (Route through CardNetwork)
    response: CardNetworkResponse = request_payment(
        card_number=pan,
        transaction_ref=transaction.transaction_ref,
        idempotency_key=transaction.idempotency_key,
        acquirer_bank_code=merchant_bank.bank_code,
        acquirer_account_number=merchant_account_number,
        amount=Decimal(transaction.amount),
        currency=transaction.currency,
    )

    transaction = db.session.get(Transaction, transaction.transaction_ref)
    if transaction is None:
        return PaymentResult(False, 'unknown', 'The payment record could not be found.')
    return _record_network_result(transaction, response)


def reconcile_card_payment(transaction_ref: str) -> PaymentResult:
    """Resume a recorded network settlement and save its latest signed outcome."""
    transaction = db.session.get(Transaction, transaction_ref)
    if transaction is None:
        return PaymentResult(False, "unknown", "The payment record could not be found.")
    if transaction.status in {"approved", "declined", "blocked", "cancelled"}:
        return PaymentResult(transaction.status == "approved", transaction.status,
                             "Payment status is final.", transaction)
    return _record_network_result(transaction, resume_payment(transaction_ref))


# Send card that is already saved in vault
#   Workflow:
#       1) Find saved card payments
#       2) Decrypt the saved card
#       3) Send the payment details to the bank (ie. Call authorise_card_payment() )
def process_vaulted_card_payment(
    *,
    transaction: Transaction,
    customer_id: int,
    token_id: str | None,
    payment_method: PaymentMethod,
) -> PaymentResult:
    """Authorise an owned saved card without returning its PAN to the browser."""
    # Retreive the card record
    record = get_active_vault_card(customer_id=customer_id, token_id=token_id)

    # Check if record exists
    if record is None:
        return PaymentResult(
            False,
            transaction.status,
            "The selected payment method is no longer available.",
            transaction,
        )
    
    try:
        # Decrypt the card's pan
        pan = decrypt_vaulted_pan(record)

    except RuntimeError:
        return PaymentResult(
            False,
            "unknown",
            "The selected payment method could not be used.",
            transaction,
        )
    
    return process_card_payment(
        transaction=transaction,
        customer_id=customer_id,
        pan=pan,
        payment_method=payment_method,
    )
