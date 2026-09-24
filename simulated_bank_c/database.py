"""Database configuration for the simulated bank service.

The bank keeps its own database connection and its own tables. Its schema does
not reference VeloraGate's tables at all, which is what allows the two systems
to be deployed, migrated, and reasoned about independently.
"""

import os
from pathlib import Path
from urllib.parse import quote_plus

from dotenv import load_dotenv
from flask import Flask
from flask_sqlalchemy import SQLAlchemy


load_dotenv(Path(__file__).resolve().parent / ".env")

db = SQLAlchemy()


def _database_uri() -> str:
    """Build a SQLAlchemy URI without storing credentials in source code."""
    if database_url := os.getenv("BANK_DATABASE_URL"):
        # SQLAlchemy needs an explicit PyMySQL driver for MySQL URLs.
        if database_url.startswith("mysql://"):
            return "mysql+pymysql://" + database_url.removeprefix("mysql://")
        return database_url

    password = os.getenv("BANK_DB_PASSWORD")
    if not password:
        raise RuntimeError(
            "BANK_DB_PASSWORD is not set. Copy .env.example to .env and add "
            "the database password, or set BANK_DATABASE_URL."
        )

    user = os.getenv("BANK_DB_USER", "avnadmin")
    host = os.getenv("BANK_DB_HOST", "")
    port = os.getenv("BANK_DB_PORT", "18489")
    name = os.getenv("BANK_DB_NAME", "simulated_bank_c")

    return (
        f"mysql+pymysql://{quote_plus(user)}:{quote_plus(password)}"
        f"@{host}:{port}/{name}"
    )


def _engine_options(database_uri: str) -> dict:
    """Return engine options appropriate for the selected database backend."""
    options: dict = {
        "pool_pre_ping": True,
        "pool_recycle": 280,
    }

    # SSL options are valid for PyMySQL but break SQLite and other drivers.
    if database_uri.startswith(("mysql://", "mysql+pymysql://")):
        ssl_options: dict[str, object] = {}
        if ca_path := os.getenv("BANK_DB_SSL_CA"):
            ssl_options["ca"] = ca_path
            ssl_options["check_hostname"] = True
        else:
            ssl_options["check_hostname"] = False

        options["connect_args"] = {"ssl": ssl_options}

    return options


def init_database(app: Flask) -> None:
    """Attach the configured SQLAlchemy database connection to a Flask app."""
    database_uri = _database_uri()
    app.config["SQLALCHEMY_DATABASE_URI"] = database_uri
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = _engine_options(database_uri)
    db.init_app(app)
