# VeloraGate database setup
#
# File name: setup_veloragate.py
'''
Data needed:
    Users:
        - 1 Admin
        - 1 Customer
        - 1 synthetic Merchant
    Payment methods:
        - 1 active card payment method

Manual setup:
- Normal merchant registration performs an ACRA check. The local seed
  supplies the synthetic merchant for this demo.
- Verify the Merchant Bank Account in the portal.
- Generate the Merchant API keys after verifying the account.

'''

import sys
import argparse
from pathlib import Path
from datetime import date
from getpass import GetPassWarning, getpass
import warnings

from sqlalchemy.exc import SQLAlchemyError

# import click
# from faker import Faker


ROOT = Path(__file__).resolve().parents[1]
VELORAGATE_DIR = ROOT / "veloragate"

# Configurations
DEFAULT_DATABASE_NAME = "veloragate"


# Methods
def _mysql_engine_options(ssl_ca=None):
    if ssl_ca:
        tls = {"ca": ssl_ca, "check_hostname": True}
    else:
        tls = {"check_hostname": False}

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

'''
def _gateway_mysql_url():
    env = dotenv_values(ROOT / "veloragate/.env")

    # Check if Database URL configured
    configured = env.get("DATABASE_URL")
    if configured:
        if configured.startswith("mysql://"):
            configured = "mysql+pymysql://" + configured.removeprefix("mysql://")
        url = make_url(configured)

        # Check DB engine
        if not url.drivername.startswith("mysql"):
            raise RuntimeError("VeloraGate DATABASE_URL is not a MySQL database.")
        
        return url, env.get("DB_SSL_CA")

    # Check password
    password = env.get('DB_PASSWORD')
    if not password:
        raise RuntimeError("VeloraGate's DB_PASSWORD is not configured.")

    return URL.create(
        'mysql+pymysql',
        username=env.get('DB_USERNAME'),
        password=password,
        host=env.get('DB_HOST'),
        port=int(env.get('DB_PORT'))
    ), env.get('DB_SSL_CA')
'''


def _create_database(app, db, original_db_name=None):
    '''Create the database if it does not exist'''
    from sqlalchemy import create_engine, text
    from sqlalchemy.exc import DBAPIError

    # Method 1: Recreate our own URL without Database name
    '''
    url, ssl_ca = _gateway_mysql_url()
    url = admin_url.set(database=None)
    '''
    # Method 2: Use existing url and engine_ stored within the object
    url = db.engine.url
    # Reuse an existing schema without requiring CREATE DATABASE permission.
    if original_db_name is None:
        try:
            with db.engine.connect():
                return
        except DBAPIError as error:
            if not error.orig.args or error.orig.args[0] != 1049:  # Unknown database.
                raise

    # Use the original database name to connect if required
    engine = create_engine(url.set(database=original_db_name), **app.config["SQLALCHEMY_ENGINE_OPTIONS"])
    try:
        with engine.begin() as conn:
            conn.execute(text(
                f"CREATE DATABASE IF NOT EXISTS `{DEFAULT_DATABASE_NAME}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            ))
    finally:
        engine.dispose()




def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original-db-name")       # Used if original db requires database name for connection

    args = parser.parse_args()

    # Load the gateway after parsing arguments so --help works before .env setup.
    for p in (str(ROOT), str(VELORAGATE_DIR)):
        if p not in sys.path:
            sys.path.insert(0, p)

    from bcrypt import hashpw, gensalt
    from sqlalchemy import select

    from app import app
    from database import db, describe_database_target
    from entity.user import User
    from entity.admin import Admin
    from entity.customer import Customer
    from entity.merchant import Merchant
    from entity.payment_method import PaymentMethod

    # Data to be seeded
    #   Format: (email, role, profile, {details})
    fixtures = (
        ("buyer@demo.test", "customer", Customer, {
            "full_name": "Demo Buyer",
            "date_of_birth": date(1995, 1, 1),
        }),
        ("merchant@demo.test", "merchant", Merchant, {
            "uen": "DEMO-ONLY",
            "business_name": "Demo Shop",
            "business_type": "shopping_net",
        }),
        ("admin@demo.test", "admin", Admin, {
            "admin_name": "Demo Admin", "security_level": "1",
        })
    )

    # One app context for creating and seeding the database 
    # Second app context not required due to lazy loading (Only connect when interacting with db)
    with app.app_context():
        url = db.engine.url
        if url.get_backend_name() != "mysql" or url.database != DEFAULT_DATABASE_NAME:
            raise RuntimeError("Expected the disposable MySQL-compatible veloragate schema.")
        print(f"Gateway target: {describe_database_target(url)}")
        if args.original_db_name:
            print(f"Schema-creation connection: {args.original_db_name}")
        if input("Type veloragate to confirm this disposable database: ").strip() != DEFAULT_DATABASE_NAME:
            raise SystemExit("Seed cancelled.")

        # Create database if not exists
        _create_database(app, db, args.original_db_name)

        '''
        # Second app context for pointing to new database for seeding 
        # NO LONGER NEEDED because of Lazy loading (Only if a database interaction is detected is a real connection attempted)
        with app.app_context():
        '''
        # Create missing tables and keep the existing data.
        db.create_all()             # Create tables

        # Seed Customer, Merchant and Admin
        for email, role, profile, fields in fixtures:
            # Create User if the email does not exist
            user = db.session.scalar(select(User).where(User.email == email))
            if user is None:
                with warnings.catch_warnings():
                    warnings.simplefilter("error", GetPassWarning)
                    password = getpass(f"Set a password for {email}: ").encode("utf-8")
                    if not 1 <= len(password) <= 72:
                        raise RuntimeError("Use a password between 1 and 72 UTF-8 bytes.")
                    if getpass(f"Confirm the password for {email}: ").encode("utf-8") != password:
                        raise RuntimeError(f"The passwords for {email} did not match.")
                user = User(email=email, role=role, account_status="active",
                            password_hash=hashpw(password, gensalt()).decode("utf-8"),
                            )
                db.session.add(user)
                db.session.flush()

            # Sanity check
            if user.role != role or user.account_status != "active":
                raise SystemExit(f"Seed stopped: unexpected role or status for {email}.")

            # Add user to respective role tables
            if db.session.get(profile, user.user_id) is None:
                db.session.add(profile(user_id=user.user_id, **fields))

        # Seed card payment method
        card = db.session.scalar(
            select(PaymentMethod).where(PaymentMethod.method_code == "card")
        )
        if card is None:
            db.session.add(
                PaymentMethod(
                    method_code="card", method_type="credit_card",
                    provider_name="Simulated Card Network",
                    api_endpoint="https://card-network.test:5004/api/network",
                    adapter_key="card", is_active=True
                )
            )
        elif not card.is_active or card.method_type != "credit_card" or card.adapter_key != "card":
            raise SystemExit("Seed stopped: review the existing card payment method.")

        # Commit all rows
        db.session.commit()
        print("Demo Seed complete")   


# Future development
#   - Create CLI:
#       * Use Click (Flask command) 
#       * Can add options (Eg. drop and recreate tables, leave current tables as is and run seed)




if __name__ == '__main__':
    try:
        main()

    except ImportError as error:
        raise SystemExit(f"Could not import {error.name or 'a module'}. Install requirements.txt in the project environment.") from None
    
    except GetPassWarning:
        raise SystemExit("Run setup in an interactive terminal with hidden password input.") from None
   
    except (EOFError, KeyboardInterrupt):
        raise SystemExit("Seed cancelled.") from None
    
    except FileNotFoundError:
        raise SystemExit("A configured file was not found. Check DB_SSL_CA in veloragate/.env.") from None
    
    except ValueError:
        raise SystemExit("A connection setting is invalid. Check DATABASE_URL or the DB_* settings.") from None
    
    except RuntimeError as error:
        raise SystemExit(f"Seed stopped: {error}") from None
    
    except Exception as error:
        # Avoid printing SQLAlchemy errors that may contain connection or row values.
        if not isinstance(error, SQLAlchemyError):
            raise

        arguments = getattr(getattr(error, "orig", None), "args", ())
        detail = f" (MySQL error {arguments[0]})" if arguments and isinstance(arguments[0], int) else ""
        raise SystemExit(f"Database setup failed{detail}. Check the connection settings and schema permissions.") from None