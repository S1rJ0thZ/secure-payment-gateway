# Test veloragate database
#
# File name: test_database_connection

import sys
from pathlib import Path

from flask import Flask
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from database import db, init_database 


app = Flask(__name__)
init_database(app)


with app.app_context():
    url = db.engine.url
    tls: dict = app.config["SQLALCHEMY_ENGINE_OPTIONS"]["connect_args"]["ssl"]

    if not (tls.get("ca") and tls.get("check_hostname")):
        raise SystemExit("Set DB_SSL_CA before connecting to TiDB Cloud")


    print(f"Target: {url.drivername} | {url.host}:{url.port} | {url.database}")

    with db.engine.connect() as conn:
        print("Ping:", conn.scalar(text("SELECT 1")))
        print("Selected database:", conn.scalar(text("SELECT DATABASE()")))
        print("Server:", conn.scalar(text("SELECT VERSION()")))
    