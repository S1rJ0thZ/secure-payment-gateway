"""Run with .venv/Scripts/python.exe card_network/app.py (port 5004)."""

import hmac
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, jsonify, request

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from card_network.service import NetworkError, NetworkService


def create_app(config=None):
    load_dotenv(Path(__file__).with_name(".env"))
    app = Flask(__name__)
    app.config.update(
        NETWORK_API_KEY=os.getenv("CARD_NETWORK_API_KEY", ""),
        NETWORK_SIGNING_KEY=os.getenv("CARD_NETWORK_SIGNING_KEY", ""),
        NETWORK_JOURNAL=os.getenv(
            "CARD_NETWORK_JOURNAL",
            str(Path(__file__).parent / "instance" / "routing.sqlite3"),
        ),
        BANKS={
            f"BANK{letter}": {
                "url": os.getenv(f"BANK_{letter}_API_URL", f"http://127.0.0.1:{port}/api/bank"),
                "api_key": os.getenv(f"BANK_{letter}_API_KEY", ""),
                "signing_key": os.getenv(f"BANK_{letter}_SIGNING_KEY", ""),
                "prefixes": os.getenv(f"BANK_{letter}_CARD_PREFIXES", prefix).split(","),
            }
            for letter, port, prefix in [("A", 5001, "424242"), ("B", 5002, "555555"), ("C", 5003, "400000")]
        },
        MAX_CONTENT_LENGTH=8192,
    )
    if config:
        app.config.update(config)
    service = NetworkService(app.config)
    app.extensions["card_network"] = service

    @app.before_request
    def authenticate_gateway():
        if request.path == "/api/network/health":
            return None
        supplied = request.headers.get("X-Card-Network-Api-Key", "")
        if not hmac.compare_digest(supplied.encode(), app.config["NETWORK_API_KEY"].encode()):
            return jsonify(error="invalid_credentials", message="Card network credentials are not valid."), 401

    @app.errorhandler(NetworkError)
    def network_error(error):
        return jsonify(error=error.code, message=error.message), error.status

    @app.get("/api/network/health")
    def health():
        return jsonify(status="ok", service="simulated-card-network")

    @app.post("/api/network/authorise")
    def authorise():
        return jsonify(service.authorise(request.get_json(silent=True)))

    @app.post("/api/network/accounts/verify")
    def verify_account():
        return jsonify(service.verify_account(request.get_json(silent=True)))

    @app.get("/api/network/authorisation/<transaction_ref>")
    def authorisation_status(transaction_ref):
        return jsonify(service.lookup(transaction_ref))

    return app


if __name__ == "__main__":
    application = create_app()
    application.run(host="127.0.0.1", port=int(os.getenv("CARD_NETWORK_PORT", "5004")), debug=False)
