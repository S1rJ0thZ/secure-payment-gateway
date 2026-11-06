import hmac
import os
import secrets
import uuid
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv
from flask import Flask, abort, flash, redirect, render_template, request, session, url_for
from werkzeug.middleware.proxy_fix import ProxyFix


load_dotenv(Path(__file__).with_name(".env"))

app = Flask(__name__)
if os.getenv("RENDER", "").strip().lower() in {"1", "true", "yes", "on"}:
    # Render terminates HTTPS at its proxy. Local/Tailscale runs continue to
    # use their directly served HTTPS connection without trusting proxy headers.
    app.wsgi_app = ProxyFix(
        app.wsgi_app,
        x_for=1,
        x_proto=1,
        x_host=1,
    )
app.config["SECRET_KEY"] = os.getenv("MERCHANT_SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_NAME"] = "external_merchant_session"
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = (
    os.getenv("SESSION_COOKIE_SECURE", os.getenv("RENDER", "false"))
    .strip()
    .lower()
    in {"1", "true", "yes", "on"}
)

PAYMENT_GATEWAY_URL = os.getenv(
    "PAYMENT_GATEWAY_URL", "https://veloragate.test:5000/api/v1/payment-intents"
)
VELORAGATE_CLIENT_ID = os.getenv("VELORAGATE_CLIENT_ID", "")
VELORAGATE_CLIENT_SECRET = os.getenv("VELORAGATE_CLIENT_SECRET", "")

PRODUCTS = [
    {"id": 1, "name": "Mock Wireless Headphone", "price": Decimal("39.90")},
    {"id": 2, "name": "Mock Smart Watch", "price": Decimal("59.50")},
    {"id": 3, "name": "Mock Bluetooth Speaker", "price": Decimal("25.00")},
    {"id": 4, "name": "Mock USB-C Hub", "price": Decimal("18.90")},
    {"id": 5, "name": "Fraud Screening Demo Item", "price": Decimal("1000.00")},
]
PRODUCTS_BY_ID = {product["id"]: product for product in PRODUCTS}       # Assign the product id as the key




def env_flag(name, default=False):
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def tls_context() -> tuple[str, str]:
    """Return the merchant service's local TLS certificate and key paths."""
    certificate_directory = Path(__file__).resolve().parents[1] / "certificates" / "local" / "merchant"
    certificate = Path(os.getenv(
        "MERCHANT_TLS_CERT_FILE", certificate_directory / "merchant.crt"
    ))
    private_key = Path(os.getenv(
        "MERCHANT_TLS_KEY_FILE", certificate_directory / "merchant.key"
    ))
    missing = [str(path) for path in (certificate, private_key) if not path.is_file()]
    if missing:
        raise RuntimeError("Missing merchant TLS file(s): " + ", ".join(missing))
    return str(certificate), str(private_key)


def tls_verify_for(url: str) -> bool | str:
    """Select the local FYP CA or the system trust store for HTTPS."""
    parsed = urlparse(url)
    if parsed.scheme.lower() != "https":
        return True

    default_ca = (
        Path(__file__).resolve().parents[1]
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
        # Public hosts such as *.onrender.com use publicly trusted
        # certificates, which Requests verifies with its normal CA bundle.
        return True

    if not ca_file.is_file():
        raise RuntimeError(f"The TLS Root CA certificate was not found: {ca_file}")
    return str(ca_file)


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
    session.pop("veloragate_order_id", None)
    session.pop("veloragate_idempotency_key", None)
    flash(f'{PRODUCTS_BY_ID[product_id]["name"]} was added to your cart.', "success")
    return redirect(url_for("index"))


@app.post("/clear")
def clear_cart():
    session.pop("cart_product_ids", None)
    session.pop("veloragate_order_id", None)
    session.pop("veloragate_idempotency_key", None)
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


@app.post("/pay/veloragate")
def process_veloragate_payment():
    cart = get_cart()
    if not cart:
        flash("Your cart is empty.", "error")
        return redirect(url_for("index"))

    if not veloragate_is_enabled():
        abort(404)

    # Keep an unfinished order idempotent across a browser retry. A production
    # merchant would persist this alongside its order rather than Flask session.
    order_id = session.get("veloragate_order_id")
    idempotency_key = session.get("veloragate_idempotency_key")
    if not order_id or not idempotency_key:
        order_id = f"ORDER-{uuid.uuid4().hex[:8].upper()}"  # hex -> Limits the UUID to first 8 chars + remove '-'
        idempotency_key = f"merchant-{uuid.uuid4()}"
        session["veloragate_order_id"] = order_id
        session["veloragate_idempotency_key"] = idempotency_key
    total = get_cart_total(cart)

    # Construct POST request header and body
    '''
    Old fix: Introduces uneccesary complexity (Just removing curly braces is easier)
        # url_for() percent-encodes braces in path parameters. Build the route with
        # a URL-safe marker first, then restore the placeholder VeloraGate replaces
        # with the real transaction reference after checkout.
        return_url = url_for(
            "payment_return",
            transaction_ref="VELORAGATE_TRANSACTION_REF",
            _external=True,
        ).replace("VELORAGATE_TRANSACTION_REF", "{transaction_ref}")

    # replace(old_substr, new_substr)   --> Find and replace a substring 
    '''

    payload = {
        "order_reference": order_id,
        "amount": str(total),
        "currency": "SGD",
        "return_url": url_for("payment_return", transaction_ref="transaction_ref", _external=True),   # generate an aboslute url (_external=True)
        # Note: The URL saved here translates the curly braces to   %7B = '{'   and     %7D = '}'
        #   * We need to change it such that we only store the payment_return and concat the transaction_ref later
    }
    headers = {
        "X-Client-ID": VELORAGATE_CLIENT_ID,
        "X-Client-Secret": VELORAGATE_CLIENT_SECRET,
        "Idempotency-Key": idempotency_key,
    }

    # Send a HTTP POST request programmatically using requests lib
    try:
        response = requests.post(
            PAYMENT_GATEWAY_URL,
            json=payload,
            headers=headers,
            timeout=(3.05, 10),
            verify=tls_verify_for(PAYMENT_GATEWAY_URL),
        )

        # Transform the json response (in HTTP response body) to python dictionary and check the type
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError("Gateway response must be a JSON object.")
        
    except (requests.RequestException, RuntimeError, ValueError):
        app.logger.exception("Payment gateway request failed")
        result = {
            "status": "fail",
            "message": "The payment service is currently unavailable. Your cart has not been cleared.",
        }
        return render_template(
            "results.html", order_id=order_id, total=total, result=result
        ), 502

    # Handle scenario where the transaction creation is not successful (HTTP response not 200 or 201)
    if response.status_code not in {200, 201}:
        gateway_message = str(result.get("message", "The gateway rejected the payment request."))
        app.logger.warning(
            "VeloraGate rejected payment intent with HTTP %s: %s",
            response.status_code,
            result.get("error", "unknown_error"),
        )
        return render_template(
            "results.html",
            order_id=order_id,
            total=total,
            result={
                "status": "fail",
                "message": f"VeloraGate rejected the payment request (HTTP {response.status_code}): {gateway_message}",
                "failure_code": result.get("error", "gateway_rejected"),
            },
        ), 502

    # Grab the checkout url sent back by VeloraGate
    checkout_url = result.get("checkout_url")
    gateway_url = urlparse(PAYMENT_GATEWAY_URL)
    parsed_checkout = urlparse(checkout_url) if isinstance(checkout_url, str) else None

    # Handle missing checkout page url
    if (
        parsed_checkout is None
        or parsed_checkout.scheme not in {"http", "https"}
        or parsed_checkout.netloc != gateway_url.netloc
        or not parsed_checkout.path.startswith("/checkout/")
    ):
        app.logger.error("Gateway returned an invalid checkout URL")
        return render_template(
            "results.html",
            order_id=order_id,
            total=total,
            result={"status": "fail", "message": "The payment service returned an invalid checkout link."},
        ), 502

    # Redirect to veloragate's checkout page
    return redirect(checkout_url, code=303)


# Receives a response and renders the merchant results page
@app.get("/payment-return/<transaction_ref>")
def payment_return(transaction_ref):
    """Retrieve a completed payment result after the hosted checkout returns."""
    if not veloragate_is_enabled():
        abort(404)

    try:
        # Send a HTTP get request from {veloragate}/api/v1/transactions/{trnasaction_ref}
        response = requests.get(
            f"{PAYMENT_GATEWAY_URL.rsplit('/payment-intents', 1)[0]}/transactions/{transaction_ref}",
            headers={
                "X-Client-ID": VELORAGATE_CLIENT_ID,
                "X-Client-Secret": VELORAGATE_CLIENT_SECRET,
            },
            timeout=(3.05, 10),
            verify=tls_verify_for(PAYMENT_GATEWAY_URL),
        )

        response.raise_for_status() # Throws error if reponse from VeloraGate is invalid

        result = response.json()    # Convert the application/json HTTP body into a python dict

        if not isinstance(result, dict):
            raise ValueError("Gateway response must be a JSON object.")
        
    except (requests.RequestException, RuntimeError, ValueError):
        app.logger.exception("Payment-status request failed")
        return render_template(
            "results.html",
            order_id="Unknown",
            total=get_cart_total(get_cart()),
            result={"status": "fail", "message": "Could not retrieve the payment result. Your cart is unchanged."},
        ), 502

    if result.get("status") == "approved":
        session.pop("cart_product_ids", None)
        session.pop("veloragate_order_id", None)
        session.pop("veloragate_idempotency_key", None)

    elif result.get("status") in {"declined", "cancelled"}:
        # A declined/cancelled intent cannot be confirmed again, so permit a
        # fresh checkout attempt while retaining the customer's cart.
        session.pop("veloragate_order_id", None)
        session.pop("veloragate_idempotency_key", None)

    # Render the results template
    return render_template(
        "results.html",
        order_id=result.get("order_reference", "Unknown"),
        total=result.get("amount", "0.00"),
        result=result,
    )


if __name__ == "__main__":
    port = int(os.getenv("MERCHANT_PORT", "8000"))
    app.run(
        host="0.0.0.0",
        port=port,
        ssl_context=tls_context(),
        debug=env_flag("FLASK_DEBUG"),
    )
