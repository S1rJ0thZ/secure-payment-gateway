import os
from pathlib import Path
from urllib.parse import quote_plus

from dotenv import load_dotenv
from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError


load_dotenv(Path(__file__).with_name(".env"))

db = SQLAlchemy()


def _database_uri() -> str:
    """Build a SQLAlchemy URI without storing credentials in source code."""
    if database_url := os.getenv("DATABASE_URL"):
        # SQLAlchemy needs an explicit PyMySQL driver for MySQL URLs.
        if database_url.startswith("mysql://"):
            return "mysql+pymysql://" + database_url.removeprefix("mysql://")
        return database_url

    password = os.getenv("DB_PASSWORD")
    user = os.getenv("DB_USERNAME")
    host = os.getenv("DB_HOST")
    port = os.getenv("DB_PORT")
    name = os.getenv("DB_NAME")

    if not (password and user and host and port and name):
        raise RuntimeError(
            "DB settings are incomplete. Copy .env.example to .env and fill in the DB_* settings, " 
            "or set DATABASE_URL."
        )

    # Use quote plus to ensure special characters use percent-encoding (URI acceptable)
    return (
        f"mysql+pymysql://{quote_plus(user)}:{quote_plus(password)}@{host}:{port}/{name}"
    )


def _get_ca_path():
    path = os.getenv("DB_SSL_CA")
    if not path:
        return None
    
    if Path(path).is_absolute():
        ca_path = Path(path)
    else:
        ca_path = Path(__file__).resolve().parent / path    # Relative from veloragate folder

    return ca_path.resolve(strict=True)


def _engine_options(database_uri: str) -> dict:
    """Return engine options appropriate for the selected database backend."""
    options: dict = {
        "pool_pre_ping": True,
        "pool_recycle": 280,        # Shorter than default
    }

    # SSL options are valid for PyMySQL but break SQLite and other drivers.
    if database_uri.startswith(("mysql://", "mysql+pymysql://")):
        ssl_options: dict[str, object] = {}
        if ca_path := _get_ca_path():
            ssl_options["ca"] = ca_path
            ssl_options["check_hostname"] = True
        else:
            # Preserve compatibility with setups that negotiate encrypted
            # transport without a local CA file. Set DB_SSL_CA in
            # production to verify the server certificate and hostname.
            ssl_options["check_hostname"] = False

        options["connect_args"] = {"ssl": ssl_options}

    return options


def init_database(app: Flask) -> None:
    """Attach the configured SQLAlchemy database connection to a Flask app."""
    database_uri = _database_uri()
    app.config["SQLALCHEMY_DATABASE_URI"] = database_uri
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False    # Don't record operations on models
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = _engine_options(database_uri)
    db.init_app(app)


def describe_database_target(url: URL) -> str:
    """Describe a database destination without exposing credentials or URL options."""
    host = url.host or "(local)"
    address = f"{host}:{url.port}" if url.port is not None else host
    return f"{url.drivername} | {address} | schema {url.database or '(none)'}"


def test():
    """Print non-secret connection settings without opening a connection."""
    # Test how the database settings resolve without logging the full URI.
    try:
        url = make_url(_database_uri())
    except (ArgumentError, RuntimeError, ValueError):
        raise SystemExit("Check the database settings in veloragate/.env.") from None
    print(f"Database target: {describe_database_target(url)}")


if __name__ == "__main__":
    test()
