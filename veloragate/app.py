import os
import secrets
from datetime import timedelta

from flask import Flask

from boundary.admin_boundary import admin_blueprint
from boundary.customer_boundary import customer_blueprint
from boundary.home_boundary import home_blueprint
from boundary.login_boundary import login_blueprint
from boundary.merchant_boundary import merchant_blueprint
from boundary.payment_boundary import payment_blueprint
from boundary.security import csrf_token, validate_csrf
from database import init_database


def _env_flag(name: str, default: bool = False) -> bool:
    """Read a conventional boolean environment variable."""
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def create_app() -> Flask:
    """Create and assemble the complete VeloraGate Flask application."""
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.getenv("SECRET_KEY") or secrets.token_hex(32)
    app.config["SESSION_COOKIE_NAME"] = "veloragate_session"
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=30)
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = _env_flag("SESSION_COOKIE_SECURE")
    app.config["SESSION_REFRESH_EACH_REQUEST"] = False

    init_database(app)

    app.before_request(validate_csrf)
    app.context_processor(lambda: {"csrf_token": csrf_token})

    app.register_blueprint(home_blueprint)
    app.register_blueprint(login_blueprint)
    app.register_blueprint(customer_blueprint)
    app.register_blueprint(merchant_blueprint)
    app.register_blueprint(admin_blueprint)
    app.register_blueprint(payment_blueprint)

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=_env_flag("FLASK_DEBUG"))
