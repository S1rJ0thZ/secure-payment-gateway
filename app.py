import os
from datetime import timedelta

from flask import Flask

from boundary.admin_boundary import admin_blueprint
from boundary.customer_boundary import customer_blueprint
from boundary.home_boundary import home_blueprint
from boundary.login_boundary import login_blueprint
from boundary.merchant_boundary import merchant_blueprint
from database import init_database


def create_app() -> Flask:
    """Create and assemble the complete VeloraGate Flask application."""
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "development-only-change-me")
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=30)
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

    init_database(app)

    app.register_blueprint(home_blueprint)
    app.register_blueprint(login_blueprint)
    app.register_blueprint(customer_blueprint)
    app.register_blueprint(merchant_blueprint)
    app.register_blueprint(admin_blueprint)

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=True)
