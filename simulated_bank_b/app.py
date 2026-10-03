"""Entry point for the standalone simulated bank service.

This runs as its own application, separate from VeloraGate. A real financial
institution is an external party reached over the network, not a module inside
a payment gateway, so the two are deliberately kept apart. VeloraGate reaches
this service over HTTP using credentials provisioned by the root SQL setup script.

Run with:  python app.py
Defaults to port 5002 so all simulated banks can run alongside VeloraGate.
"""

import os
import secrets

from flask import Flask

from boundary.bank_boundary import bank_blueprint
from boundary.settlement_boundary import settlement_blueprint
from database import init_database


def _env_flag(name: str, default: bool = False) -> bool:
    """Read a conventional boolean environment variable."""
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def create_app() -> Flask:
    """Create and assemble the simulated bank Flask application."""
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.getenv("SECRET_KEY") or secrets.token_hex(32)

    init_database(app)

    # No CSRF hook is registered here. This service has no browser session and
    # no cookies. Every request authenticates with a bank code and API key,
    # so there is no cookie for an attacker to trick a browser into replaying.
    app.register_blueprint(bank_blueprint)
    app.register_blueprint(settlement_blueprint)

    return app


app = create_app()


if __name__ == "__main__":
    port = int(os.getenv("BANK_PORT", "5002"))
    app.run(port=port, debug=_env_flag("FLASK_DEBUG"))
