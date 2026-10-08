"""Configure the shared network journal and demo cards without resetting banks.

Run --configure-env for local files, --prepare-network-db for the shared journal,
then --prepare-banks for the additive bank setup. Existing accounts, balances,
API keys and authorisation history are preserved.
"""

import argparse
import secrets
import sys
from pathlib import Path

from dotenv import dotenv_values, set_key, unset_key
from sqlalchemy import URL, create_engine, inspect, text
from sqlalchemy.engine import make_url
from werkzeug.security import check_password_hash, generate_password_hash

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from card_network.journal import RoutingJournal


DEMO_CARDS = {
    "A": ("4242424242424242", "A10000000001"),
    "B": ("5555555555554444", "B20000000001"),
    "C": ("4000000000000002", "C30000000001"),
}
NETWORK_DATABASE_NAME = "card_network"


def _mysql_engine_options(ssl_ca=None):
    tls = {"check_hostname": False}
    if ssl_ca:
        tls = {"ca": ssl_ca, "check_hostname": True}
    return {
        "pool_pre_ping": True,
        "pool_recycle": 280,
        "connect_args": {
            "ssl": tls,
            "connect_timeout": 10,
            "read_timeout": 15,
            "write_timeout": 15,
        },
    }


def _gateway_mysql_url():
    gateway = dotenv_values(ROOT / "veloragate/.env")
    configured = gateway.get("DATABASE_URL")
    if configured:
        if configured.startswith("mysql://"):
            configured = "mysql+pymysql://" + configured.removeprefix("mysql://")
        url = make_url(configured)
        if not url.drivername.startswith("mysql"):
            raise RuntimeError("VeloraGate DATABASE_URL is not a MySQL database.")
        return url, gateway.get("AIVEN_DB_SSL_CA")

    password = gateway.get("AIVEN_DB_PASSWORD")
    if not password:
        raise RuntimeError("VeloraGate's AIVEN_DB_PASSWORD is not configured.")
    return URL.create(
        "mysql+pymysql",
        username=gateway.get("AIVEN_DB_USER", "avnadmin"),
        password=password,
        host=gateway.get("AIVEN_DB_HOST"),
        port=int(gateway.get("AIVEN_DB_PORT", "3306")),
    ), gateway.get("AIVEN_DB_SSL_CA")


def prepare_network_database():
    admin_url, ssl_ca = _gateway_mysql_url()
    admin_url = admin_url.set(database=None)
    engine = create_engine(admin_url, **_mysql_engine_options(ssl_ca))
    try:
        with engine.begin() as connection:
            connection.execute(text(
                f"CREATE DATABASE IF NOT EXISTS `{NETWORK_DATABASE_NAME}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            ))
    finally:
        engine.dispose()

    target_url = admin_url.set(database=NETWORK_DATABASE_NAME)
    journal = RoutingJournal(target_url, ssl_ca=ssl_ca)
    journal.dispose()

    network_path = ROOT / "card_network/.env"
    network_path.touch(exist_ok=True)
    set_key(
        network_path,
        "CARD_NETWORK_DATABASE_URL",
        target_url.render_as_string(hide_password=False),
    )
    if ssl_ca:
        set_key(network_path, "CARD_NETWORK_DB_SSL_CA", ssl_ca)
    else:
        unset_key(network_path, "CARD_NETWORK_DB_SSL_CA")
    unset_key(network_path, "CARD_NETWORK_JOURNAL")
    print(
        "Shared card_network schema and tables are ready. "
        "Database credentials were saved without being displayed."
    )


def configure_env():
    network_path = ROOT / "card_network/.env"
    gateway_path = ROOT / "veloragate/.env"
    existing = dotenv_values(network_path) if network_path.exists() else {}
    gateway = dotenv_values(gateway_path)
    network_path.touch(exist_ok=True)
    for name in ["CARD_NETWORK_API_KEY", "CARD_NETWORK_SIGNING_KEY"]:
        value = existing.get(name) or secrets.token_urlsafe(32)
        set_key(network_path, name, value)
        set_key(gateway_path, name, value)
    set_key(network_path, "CARD_NETWORK_PORT", "5004")
    set_key(
        gateway_path,
        "CARD_NETWORK_API_URL",
        "https://card-network.test:5004/api/network",
    )
    for letter, port in [("A", 5001), ("B", 5002), ("C", 5003)]:
        bank_env_path = ROOT / f"simulated_bank_{letter.lower()}/.env"
        bank = dotenv_values(bank_env_path)
        signing_key = bank.get("BANK_SIGNING_KEY") or bank.get("SECRET_KEY")
        if not signing_key:
            signing_key = secrets.token_urlsafe(32)
            set_key(bank_env_path, "BANK_SIGNING_KEY", signing_key)
        # Seeded bank keys are documented demo credentials. Preserve explicit
        # per-bank configuration; --prepare-banks verifies it against the DB.
        api_key = existing.get(f"BANK_{letter}_API_KEY") or gateway.get(f"BANK_{letter}_API_KEY") or f"bank{letter.lower()}-demo-key"
        values = {
            f"BANK_{letter}_API_URL": existing.get(f"BANK_{letter}_API_URL") or gateway.get(f"BANK_{letter}_API_URL") or f"https://bank-{letter.lower()}.test:{bank.get('BANK_PORT') or port}/api/bank",
            f"BANK_{letter}_API_KEY": api_key,
            f"BANK_{letter}_SIGNING_KEY": signing_key,
            f"BANK_{letter}_CARD_PREFIXES": existing.get(f"BANK_{letter}_CARD_PREFIXES") or DEMO_CARDS[letter][0][:6],
        }
        for name, value in values.items():
            set_key(network_path, name, value)
    # Remove direct-bank credentials only after the network has its config.
    for name in gateway:
        if name in {"BANK_CODE", "BANK_API_URL", "BANK_API_KEY", "BANK_SIGNING_KEY"} or any(
            name.startswith(f"BANK_{letter}_") for letter in "ABC"
        ):
            unset_key(gateway_path, name)
    print("Network and gateway configuration saved. Secret values are hidden.")


def bank_engine(letter):
    env = dotenv_values(ROOT / f"simulated_bank_{letter.lower()}/.env")
    uri = env.get("BANK_DATABASE_URL")
    if uri and uri.startswith("mysql://"):
        uri = uri.replace("mysql://", "mysql+pymysql://", 1)
    if not uri:
        uri = URL.create("mysql+pymysql", username=env["BANK_DB_USER"], password=env["BANK_DB_PASSWORD"],
                         host=env["BANK_DB_HOST"], port=int(env.get("BANK_DB_PORT", "18489")), database=env["BANK_DB_NAME"])
    kwargs = {}
    if str(uri).startswith("mysql"):
        tls = {"check_hostname": False}
        if env.get("BANK_DB_SSL_CA"):
            tls = {"ca": env["BANK_DB_SSL_CA"], "check_hostname": True}
        kwargs["connect_args"] = {"ssl": tls, "connect_timeout": 10, "read_timeout": 15, "write_timeout": 15}
    return create_engine(uri, **kwargs)


def prepare_banks():
    network = dotenv_values(ROOT / "card_network/.env")
    for letter, (pan, number) in DEMO_CARDS.items():
        engine = bank_engine(letter)
        try:
            schema = inspect(engine)
            if "simulated_bank_details" not in schema.get_table_names():
                raise RuntimeError(f"Bank {letter}: expected the existing simulated_bank_details table; no reset was attempted.")
            columns = {column["name"] for column in schema.get_columns("simulated_bank_accounts")}
            with engine.connect() as conn:
                bank = conn.execute(text("SELECT api_key_hash FROM simulated_bank_details WHERE bank_code=:code"), {"code": f"BANK{letter}"}).mappings().one()
                if not check_password_hash(bank["api_key_hash"], network.get(f"BANK_{letter}_API_KEY", "")):
                    raise RuntimeError(f"Bank {letter}: network API credential does not match. No credential was rotated.")
                account = conn.execute(text("SELECT account_id, balance FROM simulated_bank_accounts WHERE account_number=:number"), {"number": number}).mappings().one()
            if "card_number_hash" not in columns:
                with engine.begin() as conn:
                    conn.execute(text("ALTER TABLE simulated_bank_accounts ADD COLUMN card_number_hash VARCHAR(255) NULL"))
            with engine.begin() as conn:
                stored = conn.execute(text("SELECT card_number_hash FROM simulated_bank_accounts WHERE account_id=:id"), {"id": account["account_id"]}).scalar_one()
                if stored and not check_password_hash(stored, pan):
                    raise RuntimeError(f"Bank {letter}: demo account already has a different card; it was not replaced.")
                if not stored:
                    conn.execute(text("UPDATE simulated_bank_accounts SET card_number_hash=:hash WHERE account_id=:id AND card_number_hash IS NULL"), {"hash": generate_password_hash(pan), "id": account["account_id"]})
                balance = conn.execute(text("SELECT balance FROM simulated_bank_accounts WHERE account_id=:id"), {"id": account["account_id"]}).scalar_one()
                if balance != account["balance"]:
                    raise RuntimeError(f"Bank {letter}: balance changed during preparation.")
            print(f"Bank {letter}: API key verified, demo card ready, balance preserved.")
        finally:
            engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--configure-env", action="store_true")
    parser.add_argument("--prepare-banks", action="store_true")
    parser.add_argument("--prepare-network-db", action="store_true")
    args = parser.parse_args()
    if not args.configure_env and not args.prepare_banks and not args.prepare_network_db:
        parser.error(
            "Choose --configure-env, --prepare-network-db and/or --prepare-banks."
        )
    if args.configure_env:
        configure_env()
    if args.prepare_network_db:
        prepare_network_database()
    if args.prepare_banks:
        prepare_banks()


if __name__ == "__main__":
    main()
