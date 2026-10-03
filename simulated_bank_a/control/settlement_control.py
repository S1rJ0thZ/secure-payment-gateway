"""Idempotent, bank-local settlement operations.

Each operation result and its balance change commit in the same database
transaction. The network may safely repeat an operation after losing a reply.
"""

import hashlib
import hmac
import json
import os
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from database import db
from entity.simulated_bank import (
    BankAuthorisation,
    BankCredit,
    BankDebit,
    BankOperationResult,
    BankReversal,
    SimulatedBankAccount,
)


_REF = re.compile(r"^[A-Za-z0-9_-]{6,64}$")
_ACCOUNT = re.compile(r"^[A-Z0-9-]{4,34}$")
_MAX_AMOUNT = Decimal("999999.99")


class SettlementInputError(ValueError):
    pass


class SettlementConflict(ValueError):
    pass


class SettlementUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class SettlementResult:
    action: str
    status: str
    operation_key: str
    operation_id: int | None
    settlement_ref: str
    authorisation_id: int | None
    debit_id: int | None
    account_number: str | None
    amount: str
    currency: str
    reason_code: str | None
    message: str
    signature: str

    def to_dict(self) -> dict:
        return vars(self).copy()


def _sign(body: dict) -> str:
    secret = os.getenv("BANK_SIGNING_KEY") or os.getenv("SECRET_KEY")
    if not secret:
        raise SettlementUnavailable("Bank signing key is not configured.")
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hmac.new(secret.encode(), encoded.encode(), hashlib.sha256).hexdigest()


def _result(*, action: str, status: str, operation_key: str,
            settlement_ref: str, amount: Decimal, currency: str,
            operation_id: int | None = None, authorisation_id: int | None = None,
            debit_id: int | None = None, account_number: str | None = None,
            reason_code: str | None = None) -> SettlementResult:
    message = f"{action.capitalize()} {status}."
    body = dict(action=action, status=status, operation_key=operation_key,
                operation_id=operation_id, settlement_ref=settlement_ref,
                authorisation_id=authorisation_id, debit_id=debit_id,
                account_number=account_number,
                amount=format(amount, ".2f"), currency=currency,
                reason_code=reason_code, message=message)
    return SettlementResult(**body, signature=_sign(body))


def _amount(value) -> Decimal:
    try:
        amount = Decimal(str(value))
        if (not amount.is_finite() or amount <= 0 or amount > _MAX_AMOUNT
                or amount != amount.quantize(Decimal("0.01"))):
            raise SettlementInputError("A positive two-decimal amount is required.")
        return amount
    except (InvalidOperation, TypeError, ValueError) as exc:
        if isinstance(exc, SettlementInputError):
            raise
        raise SettlementInputError("A positive two-decimal amount is required.") from exc


def _common(action: str, operation_key: str, settlement_ref: str,
            raw_amount, currency: str) -> tuple[str, str, Decimal, str]:
    if not isinstance(operation_key, str) or not isinstance(settlement_ref, str):
        raise SettlementInputError("Operation key and settlement reference are required.")
    if not isinstance(currency, str):
        raise SettlementInputError("Currency must be a three-letter code.")
    operation_key, settlement_ref = operation_key.strip(), settlement_ref.strip()
    currency = currency.strip().upper()
    if (not _REF.fullmatch(settlement_ref)
            or operation_key != f"{settlement_ref}-{action}"
            or len(operation_key) > 64):
        raise SettlementInputError("Operation key does not match the settlement reference.")
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise SettlementInputError("Currency must be a three-letter code.")
    return operation_key, settlement_ref, _amount(raw_amount), currency


def _digest(action: str, params: dict) -> str:
    encoded = json.dumps({"action": action, **params}, sort_keys=True,
                         separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode()).hexdigest()


def _saved(operation_key: str, request_hash: str) -> SettlementResult | None:
    saved = db.session.get(BankOperationResult, operation_key)
    if saved is None:
        return None
    if not hmac.compare_digest(saved.request_hash, request_hash):
        raise SettlementConflict("This operation key belongs to different payment details.")
    return SettlementResult(**json.loads(saved.response_json))


def _persist(result: SettlementResult, request_hash: str) -> None:
    db.session.add(BankOperationResult(
        operation_key=result.operation_key,
        action=result.action,
        request_hash=request_hash,
        status=result.status,
        response_json=json.dumps(result.to_dict(), sort_keys=True, separators=(",", ":")),
    ))


def _on_integrity_error(operation_key: str, request_hash: str) -> SettlementResult:
    db.session.rollback()
    replay = _saved(operation_key, request_hash)
    if replay is not None:
        return replay
    raise SettlementConflict("This authorisation, settlement or debit was already used.")


def debit_account(*, debit_op_key: str, settlement_ref: str,
                  authorisation_id: int, raw_amount, currency: str) -> SettlementResult:
    key, ref, amount, currency = _common("debit", debit_op_key, settlement_ref,
                                          raw_amount, currency)
    if type(authorisation_id) is not int or authorisation_id <= 0:
        raise SettlementInputError("A positive authorisation ID is required.")
    digest = _digest("debit", dict(settlement_ref=ref, authorisation_id=authorisation_id,
                                    amount=format(amount, ".2f"), currency=currency))
    try:
        if replay := _saved(key, digest):
            return replay
        auth = db.session.get(BankAuthorisation, authorisation_id)
        reason = None
        if auth is None or auth.decision != "approved" or auth.account_id is None:
            reason = "invalid_authorisation"
        elif auth.amount != amount or auth.currency != currency:
            reason = "authorisation_mismatch"
        elif db.session.scalar(select(BankDebit).where(
                BankDebit.authorisation_id == authorisation_id)) is not None:
            raise SettlementConflict("This authorisation was already debited.")
        else:
            changed = db.session.execute(update(SimulatedBankAccount).where(
                SimulatedBankAccount.account_id == auth.account_id,
                SimulatedBankAccount.status == "active",
                SimulatedBankAccount.currency == currency,
                SimulatedBankAccount.balance >= amount,
            ).values(balance=SimulatedBankAccount.balance - amount))
            if changed.rowcount != 1:
                account = db.session.get(SimulatedBankAccount, auth.account_id)
                reason = ("account_not_found" if account is None else
                          "account_not_active" if account.status != "active" else
                          "currency_mismatch" if account.currency != currency else
                          "insufficient_funds")

        if reason is None:
            record = BankDebit(debit_op_key=key, authorisation_id=authorisation_id,
                               amount=amount, currency=currency, signature="")
            db.session.add(record)
            db.session.flush()
            result = _result(action="debit", status="completed", operation_key=key,
                             operation_id=record.debit_id, settlement_ref=ref,
                             authorisation_id=authorisation_id, debit_id=record.debit_id,
                             amount=amount, currency=currency)
            record.signature = result.signature
        else:
            result = _result(action="debit", status="declined", operation_key=key,
                             settlement_ref=ref, authorisation_id=authorisation_id,
                             amount=amount, currency=currency, reason_code=reason)
        _persist(result, digest)
        db.session.commit()
        return result
    except IntegrityError:
        return _on_integrity_error(key, digest)
    except SQLAlchemyError as exc:
        db.session.rollback()
        raise SettlementUnavailable("The debit outcome could not be recorded.") from exc


def credit_account(*, credit_op_key: str, settlement_ref: str,
                   account_number: str, raw_amount, currency: str) -> SettlementResult:
    key, ref, amount, currency = _common("credit", credit_op_key, settlement_ref,
                                          raw_amount, currency)
    if not isinstance(account_number, str) or not _ACCOUNT.fullmatch(account_number.strip().upper()):
        raise SettlementInputError("A valid acquirer account number is required.")
    account_number = account_number.strip().upper()
    digest = _digest("credit", dict(settlement_ref=ref, account_number=account_number,
                                     amount=format(amount, ".2f"), currency=currency))
    try:
        if replay := _saved(key, digest):
            return replay
        account = db.session.scalar(select(SimulatedBankAccount).where(
            SimulatedBankAccount.account_number == account_number))
        reason = ("account_not_found" if account is None else
                  "account_not_active" if account.status != "active" else
                  "currency_mismatch" if account.currency != currency else None)
        if reason is None:
            changed = db.session.execute(update(SimulatedBankAccount).where(
                SimulatedBankAccount.account_id == account.account_id,
                SimulatedBankAccount.status == "active",
                SimulatedBankAccount.currency == currency,
            ).values(balance=SimulatedBankAccount.balance + amount))
            if changed.rowcount != 1:
                reason = "account_unavailable"
        if reason is None:
            record = BankCredit(credit_op_key=key, settlement_ref=ref,
                                account_id=account.account_id, amount=amount,
                                currency=currency, signature="")
            db.session.add(record)
            db.session.flush()
            result = _result(action="credit", status="completed", operation_key=key,
                             operation_id=record.credit_id, settlement_ref=ref,
                             account_number=account_number,
                             amount=amount, currency=currency)
            record.signature = result.signature
        else:
            result = _result(action="credit", status="declined", operation_key=key,
                             settlement_ref=ref, account_number=account_number,
                             amount=amount, currency=currency,
                             reason_code=reason)
        _persist(result, digest)
        db.session.commit()
        return result
    except IntegrityError:
        return _on_integrity_error(key, digest)
    except SQLAlchemyError as exc:
        db.session.rollback()
        raise SettlementUnavailable("The credit outcome could not be recorded.") from exc


def reverse_debit(*, reversal_op_key: str, settlement_ref: str,
                  debit_id: int, raw_amount, currency: str) -> SettlementResult:
    key, ref, amount, currency = _common("reversal", reversal_op_key,
                                          settlement_ref, raw_amount, currency)
    if type(debit_id) is not int or debit_id <= 0:
        raise SettlementInputError("A positive debit ID is required.")
    digest = _digest("reversal", dict(settlement_ref=ref, debit_id=debit_id,
                                       amount=format(amount, ".2f"), currency=currency))
    try:
        if replay := _saved(key, digest):
            return replay
        debit = db.session.get(BankDebit, debit_id)
        reason = None
        if debit is None or debit.debit_op_key != f"{ref}-debit":
            reason = "debit_not_found"
        elif debit.amount != amount or debit.currency != currency:
            reason = "debit_mismatch"
        elif db.session.scalar(select(BankReversal).where(BankReversal.debit_id == debit_id)):
            raise SettlementConflict("This debit was already reversed.")
        else:
            auth = db.session.get(BankAuthorisation, debit.authorisation_id)
            if auth is None or auth.account_id is None:
                reason = "account_not_found"
            else:
                changed = db.session.execute(update(SimulatedBankAccount).where(
                    SimulatedBankAccount.account_id == auth.account_id,
                ).values(balance=SimulatedBankAccount.balance + amount))
                if changed.rowcount != 1:
                    reason = "account_not_found"
        if reason is None:
            record = BankReversal(reversal_op_key=key, debit_id=debit_id, signature="")
            db.session.add(record)
            db.session.flush()
            result = _result(action="reversal", status="completed", operation_key=key,
                             operation_id=record.reversal_id, settlement_ref=ref,
                             authorisation_id=debit.authorisation_id, debit_id=debit_id,
                             amount=amount, currency=currency)
            record.signature = result.signature
        else:
            result = _result(action="reversal", status="declined", operation_key=key,
                             settlement_ref=ref, debit_id=debit_id,
                             amount=amount, currency=currency, reason_code=reason)
        _persist(result, digest)
        db.session.commit()
        return result
    except IntegrityError:
        return _on_integrity_error(key, digest)
    except SQLAlchemyError as exc:
        db.session.rollback()
        raise SettlementUnavailable("The reversal outcome could not be recorded.") from exc


def lookup_operation(action: str, operation_key: str) -> SettlementResult | None:
    if action not in {"debit", "credit", "reversal"} or not isinstance(operation_key, str):
        raise SettlementInputError("A valid action and operation key are required.")
    if not _REF.fullmatch(operation_key):
        raise SettlementInputError("A valid operation key is required.")
    try:
        saved = db.session.get(BankOperationResult, operation_key)
        if saved is None or saved.action != action:
            return None
        return SettlementResult(**json.loads(saved.response_json))
    except SQLAlchemyError as exc:
        db.session.rollback()
        raise SettlementUnavailable("The operation status could not be read.") from exc
