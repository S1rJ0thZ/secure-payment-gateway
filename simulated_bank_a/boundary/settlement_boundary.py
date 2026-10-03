"""Authenticated HTTP API for simulated bank settlement operations."""

from flask import Blueprint, jsonify, request

from boundary.bank_boundary import _authenticated_client
from control.settlement_control import (
    SettlementConflict,
    SettlementInputError,
    SettlementUnavailable,
    credit_account,
    debit_account,
    lookup_operation,
    reverse_debit,
)


settlement_blueprint = Blueprint("settlement", __name__, url_prefix="/api/bank/accounts")


def _authorised():
    return _authenticated_client() is not None


def _run(operation, **kwargs):
    try:
        return jsonify(operation(**kwargs).to_dict())
    except SettlementInputError as exc:
        return jsonify(error="invalid_request", message=str(exc)), 400
    except SettlementConflict as exc:
        return jsonify(error="idempotency_conflict", message=str(exc)), 409
    except SettlementUnavailable as exc:
        return jsonify(error="bank_unavailable", message=str(exc)), 503


def _payload():
    value = request.get_json(silent=True)
    return value if isinstance(value, dict) else None


@settlement_blueprint.post("/debits")
def debit():
    if not _authorised():
        return jsonify(error="invalid_credentials"), 401
    body = _payload()
    if body is None:
        return jsonify(error="invalid_payload"), 400
    return _run(debit_account, debit_op_key=body.get("debit_op_key"),
                settlement_ref=body.get("settlement_ref"),
                authorisation_id=body.get("authorisation_id"),
                raw_amount=body.get("amount"), currency=body.get("currency"))


@settlement_blueprint.post("/credits")
def credit():
    if not _authorised():
        return jsonify(error="invalid_credentials"), 401
    body = _payload()
    if body is None:
        return jsonify(error="invalid_payload"), 400
    return _run(credit_account, credit_op_key=body.get("credit_op_key"),
                settlement_ref=body.get("settlement_ref"),
                account_number=body.get("acquirer_account_number"),
                raw_amount=body.get("amount"), currency=body.get("currency"))


@settlement_blueprint.post("/payment-reversals")
def reversal():
    if not _authorised():
        return jsonify(error="invalid_credentials"), 401
    body = _payload()
    if body is None:
        return jsonify(error="invalid_payload"), 400
    return _run(reverse_debit, reversal_op_key=body.get("reversal_op_key"),
                settlement_ref=body.get("settlement_ref"), debit_id=body.get("debit_id"),
                raw_amount=body.get("amount"), currency=body.get("currency"))


@settlement_blueprint.get("/debits/<operation_key>")
def debit_status(operation_key):
    return _status("debit", operation_key)


@settlement_blueprint.get("/credits/<operation_key>")
def credit_status(operation_key):
    return _status("credit", operation_key)


@settlement_blueprint.get("/payment-reversals/<operation_key>")
def reversal_status(operation_key):
    return _status("reversal", operation_key)


def _status(action, operation_key):
    if not _authorised():
        return jsonify(error="invalid_credentials"), 401
    try:
        result = lookup_operation(action, operation_key)
    except SettlementInputError as exc:
        return jsonify(error="invalid_request", message=str(exc)), 400
    except SettlementUnavailable as exc:
        return jsonify(error="bank_unavailable", message=str(exc)), 503
    if result is None:
        return jsonify(error="not_found"), 404
    return jsonify(result.to_dict())
