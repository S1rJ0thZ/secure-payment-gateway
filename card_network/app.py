# Card network application
#
# File name: app.py

"""Run with .venv/Scripts/python.exe card_network/app.py (port 5004)."""

import hmac
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, jsonify, request
from sqlalchemy import URL

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from card_network.service import NetworkError, NetworkService


def _network_database_url():
    configured = os.getenv("CARD_NETWORK_DATABASE_URL")
    if configured:
        if configured.startswith("mysql://"):
            return "mysql+pymysql://" + configured.removeprefix("mysql://")
        return configured

    password = os.getenv("CARD_NETWORK_DB_PASSWORD")
    if not password:
        raise RuntimeError(
            "CARD_NETWORK_DATABASE_URL or CARD_NETWORK_DB_PASSWORD is required. "
            "Run setup_card_network.py --prepare-network-db."
        )
    return URL.create(
        "mysql+pymysql",
        username=os.getenv("CARD_NETWORK_DB_USER", "avnadmin"),
        password=password,
        host=os.getenv("CARD_NETWORK_DB_HOST"),
        port=int(os.getenv("CARD_NETWORK_DB_PORT", "3306")),
        database=os.getenv("CARD_NETWORK_DB_NAME", "card_network"),
    )


def _tls_context() -> tuple[str, str]:
    """Return the card network's local TLS certificate and key paths."""
    certificate_directory = Path(__file__).resolve().parents[1] / "certificates" / "local" / "card-network"
    certificate = Path(os.getenv(
        "CARD_NETWORK_TLS_CERT_FILE", certificate_directory / "card-network.crt"
    ))
    private_key = Path(os.getenv(
        "CARD_NETWORK_TLS_KEY_FILE", certificate_directory / "card-network.key"
    ))
    missing = [str(path) for path in (certificate, private_key) if not path.is_file()]
    if missing:
        raise RuntimeError("Missing card-network TLS file(s): " + ", ".join(missing))
    return str(certificate), str(private_key)


def create_app(config=None):
    load_dotenv(Path(__file__).with_name(".env"))

    # Initialize the card network application
    app = Flask(__name__)


    # Update app configurations
    # If custom config exists   --> Use custom config
    if config:
        app.config.update(config)

    else:
        # Default config
        app.config.update(
            NETWORK_API_KEY=os.getenv("CARD_NETWORK_API_KEY", ""),
            NETWORK_SIGNING_KEY=os.getenv("CARD_NETWORK_SIGNING_KEY", ""),
            NETWORK_DATABASE_URL=_network_database_url(),
            NETWORK_DATABASE_SSL_CA=os.getenv("CARD_NETWORK_DB_SSL_CA"),

            # Initialize dictionary of Bank details
            #   for each of the banks: initialize their URL, API keys, and Card Prefixes (for routing)
            BANKS={
                f"BANK{letter}": {
                    "url": os.getenv(
                        f"BANK_{letter}_API_URL",
                        f"https://bank-{letter.lower()}.test:{port}/api/bank",
                    ),
                    "api_key": os.getenv(f"BANK_{letter}_API_KEY", ""),
                    "signing_key": os.getenv(f"BANK_{letter}_SIGNING_KEY", ""),
                    "prefixes": os.getenv(f"BANK_{letter}_CARD_PREFIXES", prefix).split(","),
                }
                for letter, port, prefix in [("A", 5001, "424242"), ("B", 5002, "555555"), ("C", 5003, "400000")]
            },
            MAX_CONTENT_LENGTH=8192,
        )

    # Initialize Network Servive with app instance configurations
    service = NetworkService(app.config)
    app.extensions["card_network"] = service    # app.extensions (dictionary of initialized Flask extension) --> Extend app's functionalities


    # Authentication gateway
    #   app.before_request declares a function that runs before each incoming HTTP request is processed
    @app.before_request
    def authenticate_gateway():
        # If trying to check for health directly, don't allow
        if request.path == "/api/network/health":
            return None

        # Retreive the card network API key and compare
        #   If incorrect    --> Return wrong
        supplied = request.headers.get("X-Card-Network-Api-Key", "")
        if not hmac.compare_digest(supplied.encode(), app.config["NETWORK_API_KEY"].encode()):
            return jsonify(error="invalid_credentials", message="Card network credentials are not valid."), 401


    # Handle Exceptons that are raised in service.py modules
    #   @app.errorhandler(exception_obj OR HTTP_status_code)
    #       * exception_obj extends the error handler's ability to catch specific exception types (Default: HTTPException)
    #       * func(error)   --> 'error' is the default exception
    @app.errorhandler(NetworkError)
    def network_error(error):
        return jsonify(error=error.code, message=error.message), error.status


    # Checks if the card network is up
    @app.get("/api/network/health")
    def health():
        return jsonify(status="ok", service="simulated-card-network")


    # Handle authorisation requests
    @app.post("/api/network/process-payment")
    def authorise():
        # Convert json to dictionary and pass to authorise_and_settle() orchestrator
        return jsonify(service.authorise_and_settle(request.get_json(silent=True)))


    # Checks the individual bank account's details
    @app.post("/api/network/accounts/verify")
    def verify_account():
        return jsonify(service.verify_account(request.get_json(silent=True)))


    # Get authorisation status from the bank
    @app.get("/api/network/authorisation/<transaction_ref>")
    def authorisation_status(transaction_ref):
        return jsonify(service.lookup(transaction_ref))

    @app.get("/api/network/payments/<transaction_ref>")
    def payment_status(transaction_ref):
        return jsonify(service.lookup(transaction_ref))

    @app.post("/api/network/payments/<transaction_ref>/resume")
    def resume_payment(transaction_ref):
        return jsonify(service.resume(transaction_ref))


    return app


if __name__ == "__main__":
    application = create_app()
    application.run(
        host="127.0.0.1",
        port=int(os.getenv("CARD_NETWORK_PORT", "5004")),
        ssl_context=_tls_context(),
        debug=False,
    )
