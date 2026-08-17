import os
from urllib.parse import quote_plus

from dotenv import load_dotenv
from flask import Flask
from flask_sqlalchemy import SQLAlchemy


load_dotenv()

db = SQLAlchemy()


def _database_uri() -> str:
    """Build a SQLAlchemy URI without storing credentials in source code."""
    if database_url := os.getenv("DATABASE_URL"):
        return database_url

    password = os.getenv("AIVEN_DB_PASSWORD")
    if not password:
        raise RuntimeError(
            "AIVEN_DB_PASSWORD is not set. Copy .env.example to .env and add "
            "the Aiven database password."
        )

    user = os.getenv("AIVEN_DB_USER", "avnadmin")
    host = os.getenv("AIVEN_DB_HOST", "mysql-fyp-haomarcus-0793.e.aivencloud.com")
    port = os.getenv("AIVEN_DB_PORT", "18489")
    name = os.getenv("AIVEN_DB_NAME", "veloragate")

    return (
        f"mysql+pymysql://{quote_plus(user)}:{quote_plus(password)}"
        f"@{host}:{port}/{name}"
    )


def init_database(app: Flask) -> None:
    """Attach the Aiven MySQL database connection to a Flask app."""
    app.config["SQLALCHEMY_DATABASE_URI"] = _database_uri()
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {
        "pool_pre_ping": True,
        "pool_recycle": 280,
        # Aiven requires an encrypted MySQL connection. Supplying a non-empty
        # SSL mapping makes PyMySQL negotiate TLS even without a local CA file.
        "connect_args": {"ssl": {"check_hostname": False}},
    }
    db.init_app(app)
