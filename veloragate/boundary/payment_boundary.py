# Payment boundary
#
# Note: 
#   return render_template('template.html')   --> When the resource is on your gateway
#   return redirect(urlparse(function))   --> When the resource is not on your system
#
#
# Old workflow:
#   1) Merchant calls /payment-intents      (Creates a new unique transaction)
#   2) Merchant calls /checkout/transaction_ref     (Returns checkout page which receives customer's input on saved card payment)
#   3) Send payment details to /payment-intents/transaction_ref/confirm     (Verifies the card details with the bank + returns result page)
#       * Customer can click 'return to merchant'
#   4) 'Return to merchant' button sends POST request to Merchant /payment-return/transaction_ref       (Pass control to Merchant to handle payment return)
#   5) Merchant calls transactions/transaction_ref      (Retreive the transaction information)
#
# New workflow:
#   1) Merchant calls /payment-intents (Handles full payment flow and receives a response on whether the payment is valid
#       * Creates a new unique transaction
#       * Child function redirects to checkout page (with other payment methods)
#       * 

#   2) Checkout page receives the 
#
# File name: payment_boundary.py
"""Merchant payment API and gateway-hosted card checkout."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import urlparse

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, session, url_for
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from werkzeug.security import check_password_hash

from boundary.login_boundary import role_required
from boundary.security import (
    client_ip_address,
    refresh_authenticated_session,
    session_timeout_message,
)
from control.audit_log_control import record_audit_log
from control.otp_control import create_otp, validate_otp
from control.payment_control import (
    PaymentResult,
    active_card_method,
    card_payment_progress,
    process_vaulted_card_payment,
    reconcile_card_payment,
    get_active_vault_card,
    list_active_vault_cards,
)
from database import db
from entity.merchant import Merchant
from entity.merchant_api_key import MerchantAPIKey
from entity.otp import OTP
from entity.transaction import Transaction
from entity.user import User


payment_blueprint = Blueprint("payment", __name__)
CHECKOUT_LIFETIME_MINUTES = 30


def _api_error(code: str, message: str, status: int):
    return jsonify({"error": code, "message": message}), status


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _live_payment_request() -> bool:
    return request.headers.get("X-Requested-With") == "payment-progress"


def _live_payment_response(
    result: PaymentResult, transaction: Transaction, http_status: int
):
    return jsonify(
        status=result.status,
        message=result.message,
        result_url=url_for(
            "payment.payment_result", transaction_ref=transaction.transaction_ref
        ),
    ), http_status


def _merchant_from_credentials() -> Merchant | None:
    """Authenticate one server-to-server request using a hashed client secret."""
    client_id = request.headers.get("X-Client-ID", "").strip()
    client_secret = request.headers.get("X-Client-Secret", "")
    if not client_id or not client_secret:
        return None

    try:
        # Get the merchant's api key
        key = db.session.scalar(
            select(MerchantAPIKey).where(MerchantAPIKey.client_id == client_id)
        )

        # Check if key exists
        if (
            key is None
            or key.status != "active"
            or (key.expiry_time is not None and key.expiry_time < _utc_now())
            or not check_password_hash(key.client_secret_hash, client_secret)
        ):
            return None

        # Get merchant record based on api key
        merchant = db.session.get(Merchant, key.merchant_id)
        user = db.session.get(User, key.merchant_id)

        # Sanity check + Check user is active
        if merchant is None or user is None or user.account_status != "active":
            return None

        # Update the last used timing of the merchant api key
        key.last_used_at = _utc_now()
        db.session.commit()     # Commit only once to ensure atomicity 
        return merchant
    
    except SQLAlchemyError:
        db.session.rollback()   # Roll back in case of db failure
        return None


def _parse_amount(value) -> Decimal | None:
    try:
        amount = Decimal(str(value))
        if (
            not amount.is_finite()
            or amount <= 0
            or amount > Decimal("999999.99")
            or amount != amount.quantize(Decimal("0.01"))
        ):
            return None
    except (InvalidOperation, TypeError, ValueError):
        return None
    return amount


def _safe_next_path(value: str | None) -> str | None:
    if not value:
        return None
    parsed = urlparse(value)
    if parsed.scheme or parsed.netloc or not value.startswith("/") or value.startswith("//"):
        return None
    return value


def _valid_merchant_return_url(value: object) -> str | None:
    """Validate a browser-return URL supplied by an authenticated merchant."""
    if value in (None, ""):
        return None
    url = str(value).strip()
    parsed = urlparse(url)
    if len(url) > 2048 or parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return url


def _transaction_view(transaction: Transaction) -> dict:
    return {
        "transaction_ref": transaction.transaction_ref,
        "order_reference": transaction.order_reference,
        "amount": str(transaction.amount),
        "currency": transaction.currency,
        "status": transaction.status,
        "failure_code": transaction.failure_code,
        "settlement_status": transaction.settlement_status,
        "settlement_ref": transaction.settlement_ref,
        "settlement_failure_code": transaction.settlement_failure_code,
        "checkout_url": url_for("payment.checkout", transaction_ref=transaction.transaction_ref, _external=True),
        "expires_at": transaction.checkout_expires_at.isoformat() + "Z",
    }


@payment_blueprint.post("/api/v1/payment-intents")
def create_payment_intent():
    """
    Create the durable pending Transactions row before browser redirection.
        Input: application/json
        Output: 
    """
    merchant = _merchant_from_credentials()
    if merchant is None:
        return _api_error("invalid_credentials", "Merchant API credentials are not valid.", 401)

    # request.get_json()    --> Convert json data (in web request's body) to python dictionary, NOT HTTP request headers (DO request.headers instead )
    #   Params:
    #       * silent=True   -> Returns None if json is broken
    payload = request.get_json(silent=True)
    
    # Check the type
    if not isinstance(payload, dict):
        return _api_error("invalid_payload", "A JSON request body is required.", 400)

    # Validate json input
    raw_order_reference = payload.get("order_reference")
    order_reference = (
        raw_order_reference.strip()
        if isinstance(raw_order_reference, str)
        else ""
    )
    currency = str(payload.get("currency", "SGD")).strip().upper()
    return_url = _valid_merchant_return_url(payload.get("return_url"))
    idempotency_key = request.headers.get("Idempotency-Key", "").strip()
    amount = _parse_amount(payload.get("amount"))

    if not order_reference or len(order_reference) > 128:
        return _api_error("invalid_order_reference", "A valid order reference is required.", 400)
    if payload.get("return_url") not in (None, "") and return_url is None:
        return _api_error("invalid_return_url", "return_url must be an absolute HTTP(S) URL.", 400)
    if amount is None:
        return _api_error("invalid_amount", "Amount must be positive with at most two decimal places.", 400)
    if len(currency) != 3 or not currency.isalpha():
        return _api_error("invalid_currency", "Currency must be a three-letter code.", 400)
    if not 16 <= len(idempotency_key) <= 64:
        return _api_error("invalid_idempotency_key", "Provide a 16-64 character Idempotency-Key header.", 400)

    try:
        # Check if transaction already exists (Idempotency key prevents duplicate transactions)
        #   * Only retrieve records with same Idempotency Key
        existing = db.session.scalar(
            select(Transaction).where(
                Transaction.merchant_id == merchant.user_id,
                Transaction.idempotency_key == idempotency_key,
            )
        )

        # If record already exists (idempotency key for a merchant exists)  --> Don't create new transactions
        if existing:
            # Check for db corruption (Another transaction with the same Idempotency Key but different details exist) 
            if (
                existing.amount != amount
                or existing.currency != currency
                or existing.order_reference != order_reference
                or existing.merchant_return_url != return_url
            ):
                return _api_error("idempotency_conflict", "This idempotency key was used for another payment request.", 409)

            # Return success (Transaction already created)
            return jsonify(_transaction_view(existing)), 200


        # Create new transaction (Since no prior unique idempotency key)
        transaction = Transaction(
            # UUIDv7 is available on Python 3.14+; keep local older runtimes working.
            transaction_ref=str(getattr(uuid, "uuid7", uuid.uuid4)()),
            merchant_id=merchant.user_id,
            order_reference=order_reference,
            merchant_return_url=return_url,
            amount=amount,
            currency=currency,
            transaction_type="payment",
            status="pending",
            idempotency_key=idempotency_key,
            checkout_expires_at=_utc_now() + timedelta(minutes=CHECKOUT_LIFETIME_MINUTES),
        )
        db.session.add(transaction)
        db.session.flush()      # Store the new record in current session first
        response = _transaction_view(transaction)       # Return transaction details as a response
        db.session.commit()     # Commit current transaction first

    except IntegrityError:
        db.session.rollback()
        return _api_error("idempotency_conflict", "A duplicate payment request was detected.", 409)
    except SQLAlchemyError:
        db.session.rollback()
        return _api_error("payment_unavailable", "The payment request could not be created.", 503)
    
    # Record in the audit log 
    record_audit_log(
        action="payment_intent.created",
        entity_type="transaction",
        actor_id=merchant.user_id,
        target_id=merchant.user_id,
        entity_id=transaction.transaction_ref,
        ip_address=client_ip_address(),
        metadata={"amount": str(amount), "currency": currency, "result": "pending"},
    )

    # New transaction successfully created
    return jsonify(response), 201


@payment_blueprint.get("/checkout/<transaction_ref>")
def checkout(transaction_ref: str):
    # Get transaction record
    transaction = db.session.get(Transaction, transaction_ref)

    # Check transaction record's status (Is there a record? Is it still pending?, Has it expired?)
    if transaction is None:
        abort(404)
    if transaction.status not in {"pending", "unknown", "requires_otp"} or transaction.checkout_expires_at < _utc_now():
        return render_template("payment_result.html", transaction=transaction, message="This payment link is no longer available."), 410

    timeout_reason = refresh_authenticated_session()
    if timeout_reason is not None:
        flash(session_timeout_message(timeout_reason), "info")

    # Check from session token if user exists and retreive their record
    user_id = session.get("user_id")
    user = db.session.get(User, user_id) if user_id else None

    # Validate the user's role and account status
    if user is None or user.role != "customer" or user.account_status != "active":
        # url_for("blueprint.funcName", kargs**)
        next_path = url_for("payment.checkout", transaction_ref=transaction_ref)    # Set the route to be redirected to after we render the current page
        flash("Log in as a customer to continue to secure checkout.", "info")

        # Redirect to the to login page to request authorisation and set the next route
        #   redirect(url, next)
        #       * next    --> Set the next path after rendering the current page
        return redirect(url_for("auth.login", next=next_path, context="checkout"))

    if transaction.status == "requires_otp":
        if transaction.customer_id != user.user_id:
            abort(404)
        return redirect(
            url_for("payment.verify_payment_otp", transaction_ref=transaction_ref)
        )
    
    # Once a transaction has been assessed, keep it bound to that payment
    # method. This lets an OTP challenge return safely to checkout without
    # silently switching the card underneath the recorded fraud assessment.
    vault_cards = list_active_vault_cards(user.user_id)
    if transaction.card_token_id is not None:
        vault_cards = [
            card for card in vault_cards if card.token_id == transaction.card_token_id
        ]

    # Render checkout page with cards that belong only to this signed-in customer.
    return render_template(
        "checkout.html",
        transaction=transaction,
        checkout_customer=user,
        vault_cards=vault_cards,
    )


@payment_blueprint.post("/api/v1/payment-intents/<transaction_ref>/confirm")
@role_required("customer")
def confirm_payment_intent(transaction_ref: str):
    '''
    Process payment:
        - Retrieve and validate the selected card
        - Start processing payment (Approval & Settlement)
    '''
    # Get transaction record and check that:
    #   * Transaction exists
    #   * Transaction is still pending
    #   * Transaction has not expired
    transaction = db.session.get(Transaction, transaction_ref)
    if transaction is None:
        abort(404)
    if transaction.status not in {"pending", "unknown"} or transaction.checkout_expires_at < _utc_now():
        return render_template("payment_result.html", transaction=transaction, message="This payment can no longer be confirmed."), 409

    # The browser submits only an opaque vault token. Ownership and active
    # status are checked against the signed-in customer before decryption.
    token_id = request.form.get("vault_token_id")

    # Retrieve vaulted card record
    selected_card = get_active_vault_card(
        customer_id=session["user_id"], token_id=token_id
    )

    # Check if card record exists
    if selected_card is None:
        if _live_payment_request():
            return jsonify(
                error="payment_method_unavailable",
                message="Choose an available saved payment method.",
            ), 400
        flash("Choose an available saved payment method.", "error")
        return redirect(url_for("payment.checkout", transaction_ref=transaction_ref))

    # Check if card method is active
    payment_method = active_card_method()
    if payment_method is None:
        if _live_payment_request():
            return jsonify(
                error="payment_method_unavailable",
                message="Card payments are not currently available.",
            ), 503
        return render_template("payment_result.html", transaction=transaction, message="Card payments are not currently available."), 503

    if transaction.customer_id is not None and transaction.customer_id != session["user_id"]:
        abort(404)
    if transaction.customer_id is None:
        transaction.customer_id = session["user_id"]
        try:
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            if _live_payment_request():
                return jsonify(
                    error="payment_unavailable",
                    message="The payment could not be started. Please try again.",
                ), 503
            return render_template(
                "payment_result.html",
                transaction=transaction,
                message="The payment could not be started. Please try again.",
            ), 503

    # Authorize card payment
    result = process_vaulted_card_payment(
        transaction=transaction,
        customer_id=session["user_id"],
        token_id=selected_card.token_id,
        payment_method=payment_method,
    )

    if result.status == "requires_otp":
        otp_created, otp_message = create_otp(
            session["user_id"],
            tx_ref=transaction_ref,
            ip_address=client_ip_address(),
        )
        if not otp_created:
            transaction.status = "unknown"
            transaction.failure_code = "otp_delivery_failed"
            try:
                db.session.commit()
            except SQLAlchemyError:
                db.session.rollback()
            result = PaymentResult(
                False,
                "unknown",
                "The verification code could not be delivered. Please try again.",
                transaction,
            )
        else:
            flash(otp_message, "success")

    # Record audit log of payment
    record_audit_log(
        action=f"payment.{result.status}",
        entity_type="transaction",
        actor_id=session["user_id"],
        target_id=transaction.merchant_id,
        entity_id=transaction_ref,
        ip_address=client_ip_address(),
        metadata={"result": result.status},
    )

    if result.status == "requires_otp":
        if _live_payment_request():
            return jsonify(
                status=result.status,
                message=result.message,
                next_url=url_for(
                    "payment.verify_payment_otp", transaction_ref=transaction_ref
                ),
            ), 202
        return redirect(
            url_for("payment.verify_payment_otp", transaction_ref=transaction_ref)
        )

    # Render the payment result page
    http_status = 200 if result.success else 202 if result.status == "unknown" else 409
    if _live_payment_request():
        return _live_payment_response(
            result, result.transaction or transaction, http_status
        )
    return render_template("payment_result.html", transaction=result.transaction or transaction, message=result.message), http_status


@payment_blueprint.get("/checkout/<transaction_ref>/progress")
@role_required("customer")
def payment_progress(transaction_ref: str):
    transaction = db.session.get(Transaction, transaction_ref)
    if transaction is None or transaction.customer_id != session["user_id"]:
        abort(404)
    response = card_payment_progress(transaction)
    response["result_url"] = url_for(
        "payment.payment_result", transaction_ref=transaction_ref
    )
    return jsonify(response)


@payment_blueprint.get("/checkout/<transaction_ref>/result")
@role_required("customer")
def payment_result(transaction_ref: str):
    transaction = db.session.get(Transaction, transaction_ref)
    if transaction is None or transaction.customer_id != session["user_id"]:
        abort(404)
    if transaction.status in {"pending", "requires_otp", "processing"}:
        return redirect(url_for("payment.checkout", transaction_ref=transaction_ref))
    messages = {
        "approved": "Payment settled.",
        "declined": "Payment declined.",
        "blocked": "Payment blocked.",
        "flagged": "This payment is awaiting manual review.",
        "unknown": "Payment outcome requires reconciliation.",
        "cancelled": "Payment cancelled.",
    }
    return render_template(
        "payment_result.html",
        transaction=transaction,
        message=messages.get(transaction.status, "Payment status updated."),
    )


@payment_blueprint.route("/checkout/<transaction_ref>/otp", methods=["GET", "POST"])
@role_required("customer")
def verify_payment_otp(transaction_ref: str):
    transaction = db.session.get(Transaction, transaction_ref)
    if transaction is None or transaction.customer_id != session["user_id"]:
        abort(404)
    if transaction.checkout_expires_at < _utc_now():
        transaction.status = "cancelled"
        transaction.failure_code = "checkout_expired"
        db.session.commit()
        return render_template(
            "payment_result.html",
            transaction=transaction,
            message="This payment verification has expired.",
        ), 410
    if transaction.status != "requires_otp":
        return render_template(
            "payment_result.html",
            transaction=transaction,
            message="This payment is not waiting for a verification code.",
        ), 409

    if request.method == "GET":
        return render_template("verify-payment.html", transaction=transaction)

    otp = request.form.get("otp", "").strip()
    if len(otp) != 6 or not otp.isdigit():
        if _live_payment_request():
            return jsonify(
                error="invalid_otp",
                message="The verification code must contain exactly six digits.",
            ), 400
        flash("The verification code must contain exactly six digits.", "error")
        return render_template("verify-payment.html", transaction=transaction), 400
    if not validate_otp(
        session["user_id"], otp, tx_ref=transaction_ref
    ):
        if _live_payment_request():
            return jsonify(
                error="invalid_otp",
                message="The verification code is incorrect, expired, or inactive.",
            ), 400
        flash("The verification code is incorrect, expired, or inactive.", "error")
        return render_template("verify-payment.html", transaction=transaction), 400

    payment_method = active_card_method()
    if payment_method is None or transaction.card_token_id is None:
        if _live_payment_request():
            return jsonify(
                error="payment_method_unavailable",
                message="The assessed payment method is no longer available.",
            ), 503
        return render_template(
            "payment_result.html",
            transaction=transaction,
            message="The assessed payment method is no longer available.",
        ), 503

    result = process_vaulted_card_payment(
        transaction=transaction,
        customer_id=session["user_id"],
        token_id=transaction.card_token_id,
        payment_method=payment_method,
        otp_verified=True,
    )
    record_audit_log(
        action=f"payment.{result.status}",
        entity_type="transaction",
        actor_id=session["user_id"],
        target_id=transaction.merchant_id,
        entity_id=transaction_ref,
        ip_address=client_ip_address(),
        metadata={"result": result.status, "otp_verified": True},
    )
    http_status = 200 if result.success else 202 if result.status == "unknown" else 409
    if _live_payment_request():
        return _live_payment_response(
            result, result.transaction or transaction, http_status
        )
    return render_template(
        "payment_result.html",
        transaction=result.transaction or transaction,
        message=result.message,
    ), http_status


@payment_blueprint.post("/checkout/<transaction_ref>/otp/back")
@role_required("customer")
def leave_payment_otp(transaction_ref: str):
    """Pause an OTP challenge and return to the retryable checkout screen."""
    transaction = db.session.get(Transaction, transaction_ref)
    if transaction is None or transaction.customer_id != session["user_id"]:
        abort(404)
    if (
        transaction.status != "requires_otp"
        or transaction.checkout_expires_at < _utc_now()
    ):
        return redirect(url_for("payment.checkout", transaction_ref=transaction_ref))

    try:
        db.session.execute(
            update(OTP)
            .where(
                OTP.user_id == session["user_id"],
                OTP.tx_ref == transaction_ref,
                OTP.is_active.is_(True),
            )
            .values(is_active=False)
        )
        transaction.status = "pending"
        transaction.failure_code = None
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        flash("The verification step could not be paused. Please try again.", "error")
        return redirect(
            url_for("payment.verify_payment_otp", transaction_ref=transaction_ref)
        )

    record_audit_log(
        action="payment.otp_paused",
        entity_type="transaction",
        actor_id=session["user_id"],
        target_id=transaction.merchant_id,
        entity_id=transaction_ref,
        ip_address=client_ip_address(),
        metadata={"result": "pending"},
    )
    flash("Verification paused. You can restart it from the payment page.", "info")
    return redirect(url_for("payment.checkout", transaction_ref=transaction_ref))


@payment_blueprint.post("/checkout/<transaction_ref>/otp/resend")
@role_required("customer")
def resend_payment_otp(transaction_ref: str):
    transaction = db.session.get(Transaction, transaction_ref)
    if (
        transaction is None
        or transaction.customer_id != session["user_id"]
        or transaction.status != "requires_otp"
        or transaction.checkout_expires_at < _utc_now()
    ):
        abort(404)
    otp_created, message = create_otp(
        session["user_id"],
        tx_ref=transaction_ref,
        ip_address=client_ip_address(),
    )
    flash(message, "success" if otp_created else "error")
    return redirect(
        url_for("payment.verify_payment_otp", transaction_ref=transaction_ref)
    )


# Send merchant payment results
@payment_blueprint.get("/api/v1/transactions/<transaction_ref>")
def merchant_transaction_status(transaction_ref: str):
    # Get merchant record
    merchant = _merchant_from_credentials()
    if merchant is None:
        return _api_error("invalid_credentials", "Merchant API credentials are not valid.", 401)

    # Retreive the transaction record from the transaction reference
    transaction = db.session.get(Transaction, transaction_ref)
    if transaction is None or transaction.merchant_id != merchant.user_id:
        return _api_error("not_found", "The payment transaction was not found.", 404)
    
    return jsonify(_transaction_view(transaction))


@payment_blueprint.post("/api/v1/transactions/<transaction_ref>/reconcile")
def merchant_reconcile_transaction(transaction_ref: str):
    merchant = _merchant_from_credentials()
    if merchant is None:
        return _api_error("invalid_credentials", "Merchant API credentials are not valid.", 401)
    transaction = db.session.get(Transaction, transaction_ref)
    if transaction is None or transaction.merchant_id != merchant.user_id:
        return _api_error("not_found", "The payment transaction was not found.", 404)
    result = reconcile_card_payment(transaction_ref)
    return jsonify(_transaction_view(result.transaction or transaction))


@payment_blueprint.post("/api/v1/tokens")
def deprecated_token_endpoint():
    return _api_error(
        "hosted_checkout_required",
        "Use the gateway-hosted checkout rather than embedded card fields.",
        410,
    )
