import hmac
import os
import secrets
import uuid
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import requests
from dotenv import load_dotenv
from flask import Flask, abort, flash, redirect, render_template, request, session, url_for


load_dotenv(Path(__file__).with_name(".env"))

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("MERCHANT_SECRET_KEY") or secrets.token_hex(32)

PAYMENT_GATEWAY_URL = os.getenv(
    "PAYMENT_GATEWAY_URL", "http://127.0.0.1:5000/api/payments"
)
VELORAGATE_CLIENT_ID = os.getenv("VELORAGATE_CLIENT_ID", "")
VELORAGATE_CLIENT_SECRET = os.getenv("VELORAGATE_CLIENT_SECRET", "")

PRODUCTS = [
    {"id": 1, "name": "Mock Wireless Headphone", "price": Decimal("39.90")},
    {"id": 2, "name": "Mock Smart Watch", "price": Decimal("59.50")},
    {"id": 3, "name": "Mock Bluetooth Speaker", "price": Decimal("25.00")},
    {"id": 4, "name": "Mock USB-C Hub", "price": Decimal("18.90")},
]
PRODUCTS_BY_ID = {product["id"]: product for product in PRODUCTS}


def env_flag(name, default=False):
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def veloragate_is_enabled():
    return (
        env_flag("VELORAGATE_ENABLED")
        and bool(VELORAGATE_CLIENT_ID)
        and bool(VELORAGATE_CLIENT_SECRET)
    )


def csrf_token():
    token = session.get("_csrf_token")
    if token is None:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": csrf_token}


@app.before_request
def validate_csrf():
    if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
        return

    expected = session.get("_csrf_token")
    supplied = request.form.get("_csrf_token") or request.headers.get("X-CSRF-Token")
    if (
        not expected
        or not supplied
        or not hmac.compare_digest(str(expected), str(supplied))
    ):
        abort(400, description="Invalid or missing CSRF token.")


def get_cart():
    product_ids = session.get("cart_product_ids", [])
    return [PRODUCTS_BY_ID[product_id] for product_id in product_ids if product_id in PRODUCTS_BY_ID]


def get_cart_total(cart):
    return sum((item["price"] for item in cart), Decimal("0.00"))


@app.get("/")
def index():
    return render_template("shop.html", products=PRODUCTS, cart=get_cart())


@app.post("/add")
def add_item():
    try:
        product_id = int(request.form.get("product_id", ""))
    except ValueError:
        abort(400, description="Invalid product ID.")

    if product_id not in PRODUCTS_BY_ID:
        abort(404, description="Product not found.")

    product_ids = session.get("cart_product_ids", [])
    product_ids.append(product_id)
    session["cart_product_ids"] = product_ids
    flash(f'{PRODUCTS_BY_ID[product_id]["name"]} was added to your cart.', "success")
    return redirect(url_for("index"))


@app.post("/clear")
def clear_cart():
    session.pop("cart_product_ids", None)
    flash("Your cart was cleared.", "success")
    return redirect(url_for("index"))


@app.get("/checkout")
def checkout_page():
    cart = get_cart()
    if not cart:
        flash("Add an item before checking out.", "error")
        return redirect(url_for("index"))

    return render_template(
        "checkout.html",
        cart=cart,
        total=get_cart_total(cart),
        veloragate_enabled=veloragate_is_enabled(),
    )


def card_number_is_valid(card_number):
    if not card_number.isdigit() or not 13 <= len(card_number) <= 19:
        return False

    total = 0
    for index, character in enumerate(reversed(card_number)):
        digit = int(character)
        if index % 2 == 1:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


def expiry_is_valid(expiry):
    try:
        month_text, year_text = expiry.split("/", maxsplit=1)
        month = int(month_text)
        year = int(year_text)
        if len(year_text) == 2:
            year += 2000
        if not 1 <= month <= 12:
            return False
    except (TypeError, ValueError):
        return False

    now = datetime.now()
    return (year, month) >= (now.year, now.month)


@app.post("/pay/card")
def process_card_payment():
    cart = get_cart()
    if not cart:
        flash("Your cart is empty.", "error")
        return redirect(url_for("index"))

    cardholder_name = request.form.get("cardholder_name", "").strip()
    card_number = (
        request.form.get("card_number", "").strip().replace(" ", "").replace("-", "")
    )
    expiry = request.form.get("expiry", "").strip()
    security_code = request.form.get("security_code", "").strip()

    if (
        not cardholder_name
        or not card_number_is_valid(card_number)
        or not expiry_is_valid(expiry)
        or not security_code.isdigit()
        or len(security_code) not in {3, 4}
    ):
        flash("Enter valid test-card details. Do not use a real card.", "error")
        return redirect(url_for("checkout_page"))

    order_id = f"ORDER-{uuid.uuid4().hex[:8].upper()}"
    total = get_cart_total(cart)
    result = {
        "status": "success",
        "payment_method": f"Test card ending in {card_number[-4:]}",
        "message": "Mock card payment approved.",
    }

    session.pop("cart_product_ids", None)
    return render_template(
        "results.html", order_id=order_id, total=total, result=result
    )


@app.post("/pay/veloragate")
def process_veloragate_payment():
    cart = get_cart()
    if not cart:
        flash("Your cart is empty.", "error")
        return redirect(url_for("index"))

    if not veloragate_is_enabled():
        abort(404)

    order_id = f"ORDER-{uuid.uuid4().hex[:8].upper()}"
    total = get_cart_total(cart)

    payload = {
        "order_reference": order_id,
        "amount": str(total),
        "currency": "SGD",
    }
    headers = {
        "X-Client-ID": VELORAGATE_CLIENT_ID,
        "X-Client-Secret": VELORAGATE_CLIENT_SECRET,
    }

    try:
        response = requests.post(
            PAYMENT_GATEWAY_URL,
            json=payload,
            headers=headers,
            timeout=(3.05, 10),
        )
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError("Gateway response must be a JSON object.")
    except (requests.RequestException, ValueError):
        app.logger.exception("Payment gateway request failed")
        result = {
            "status": "fail",
            "message": "The payment service is currently unavailable. Your cart has not been cleared.",
        }
        return render_template(
            "results.html", order_id=order_id, total=total, result=result
        ), 502

    gateway_status = str(result.get("status", "")).strip().lower()
    accepted_statuses = {"accepted", "approved", "created", "pending", "success"}
    if gateway_status not in accepted_statuses:
        return render_template(
            "results.html", order_id=order_id, total=total, result=result
        ), 402

    session.pop("cart_product_ids", None)
    return render_template(
        "results.html", order_id=order_id, total=total, result=result
    )


if __name__ == "__main__":
    port = int(os.getenv("MERCHANT_PORT", "8000"))
    app.run(port=port, debug=env_flag("FLASK_DEBUG"))
