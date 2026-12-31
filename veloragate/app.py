import os
import secrets
from datetime import timedelta
from pathlib import Path

from flask import Flask
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.serving import is_running_from_reloader

from boundary.admin_boundary import admin_blueprint
from boundary.customer_boundary import customer_blueprint
from boundary.fraud_api import fraud_blueprint
from boundary.home_boundary import home_blueprint
from boundary.login_boundary import login_blueprint
from boundary.merchant_boundary import merchant_blueprint
from boundary.payment_boundary import payment_blueprint
from boundary.security import csrf_token, validate_csrf
from control.fraud_model_asset_control import prepare_local_fraud_model
from control.fraud_model_control import FraudModelError, load_fraud_model
from control.login_rate_limit_control import LoginRateLimiter
from database import init_database


def _env_flag(name: str, default: bool = False) -> bool:
    """Read a conventional boolean environment variable."""
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _positive_env_int(name: str, default: int) -> int:
    """Read a positive integer setting, falling back to a safe default."""
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        return default
    return value if value > 0 else default


def _tls_context() -> tuple[str, str]:
    """Return VeloraGate's local TLS certificate and private-key paths."""
    certificate_directory = Path(__file__).resolve().parents[1] / "certificates" / "local" / "veloragate"
    certificate = Path(os.getenv(
        "VELORAGATE_TLS_CERT_FILE", certificate_directory / "veloragate.crt"
    ))
    private_key = Path(os.getenv(
        "VELORAGATE_TLS_KEY_FILE", certificate_directory / "veloragate.key"
    ))
    missing = [str(path) for path in (certificate, private_key) if not path.is_file()]
    if missing:
        raise RuntimeError("Missing VeloraGate TLS file(s): " + ", ".join(missing))
    return str(certificate), str(private_key)


def create_app() -> Flask:
    """Create and assemble the complete VeloraGate Flask application."""
    app = Flask(__name__)
    if _env_flag("RENDER"):
        # Render terminates HTTPS at its proxy. Trust exactly one proxy hop so
        # Flask generates public HTTPS checkout URLs instead of internal HTTP
        # URLs. Local/Tailscale runs do not enable this middleware.
        app.wsgi_app = ProxyFix(
            app.wsgi_app,
            x_for=1,
            x_proto=1,
            x_host=1,
        )
    app.config["SECRET_KEY"] = os.getenv("SECRET_KEY") or secrets.token_hex(32)
    app.config["SESSION_COOKIE_NAME"] = "veloragate_session"
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=30)
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = _env_flag(
        "SESSION_COOKIE_SECURE", _env_flag("RENDER")
    )
    app.config["SESSION_REFRESH_EACH_REQUEST"] = False
    app.config["SESSION_IDLE_TIMEOUT_SECONDS"] = _positive_env_int(
        "SESSION_IDLE_TIMEOUT_SECONDS", 1800
    )
    app.config["LOGIN_RATE_LIMIT_ATTEMPTS"] = _positive_env_int(
        "LOGIN_RATE_LIMIT_ATTEMPTS", 5
    )
    app.config["LOGIN_RATE_LIMIT_WINDOW_SECONDS"] = _positive_env_int(
        "LOGIN_RATE_LIMIT_WINDOW_SECONDS", 300
    )

    app.extensions["login_rate_limiter"] = LoginRateLimiter(
        max_attempts=app.config["LOGIN_RATE_LIMIT_ATTEMPTS"],
        window_seconds=app.config["LOGIN_RATE_LIMIT_WINDOW_SECONDS"],
    )

    init_database(app)

    app.before_request(validate_csrf)
    app.context_processor(lambda: {"csrf_token": csrf_token})

    app.register_blueprint(home_blueprint)
    app.register_blueprint(login_blueprint)
    app.register_blueprint(customer_blueprint)
    app.register_blueprint(merchant_blueprint)
    app.register_blueprint(admin_blueprint)
    app.register_blueprint(payment_blueprint)
    app.register_blueprint(fraud_blueprint)

    return app




# Define global application variable (For production servers)
app = create_app()


# App run logic
def main():
    debug = _env_flag("FLASK_DEBUG")
    if not _env_flag("RENDER") and (not debug or is_running_from_reloader()):
        try:
            release_model = prepare_local_fraud_model()
            if release_model is not None:
                os.environ["FRAUD_MODEL_PATH"] = str(release_model)
                load_fraud_model()
        except (FraudModelError, OSError) as exc:
            raise SystemExit(f"Fraud model startup failed: {exc}") from None

    app.run(
        host="0.0.0.0",
        port=int(os.getenv("VELORAGATE_PORT", "5000")),
        ssl_context=_tls_context(),
        debug=debug,
    )


if __name__ == "__main__":
    main()
