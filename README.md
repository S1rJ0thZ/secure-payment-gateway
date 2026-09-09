# VeloraGate Flask Frontend

VeloraGate is a Flask application with separate customer, merchant and administrator portals. Account registration, email OTP activation, login, profile updates, password changes and merchant API credential management use the Flask/SQLAlchemy backend. Merchant registration also checks the submitted UEN, registered status and business name against ACRA's monthly open dataset on Data.gov.sg. Payment, reporting and fraud-management screens that do not yet have backend services remain clearly marked preview interactions.

## Run

1. Create and activate a virtual environment.
2. Install the dependencies:

```bash
pip install -r requirements.txt
```

3. Copy `.env.example` to `.env` and configure either `DATABASE_URL` or the Aiven MySQL variables.
4. Run `schema_merchant_api_keys.sql` and `schema_audit_logs.sql` once in the Aiven Query Editor to create the merchant credential and audit-history tables.
5. Start the application:

```bash
python app.py
```

Open http://127.0.0.1:5000

`FLASK_DEBUG` is disabled by default. Enable it only for local development. When the app is served over HTTPS, set `SESSION_COOKIE_SECURE=true`. For Aiven MySQL deployments, set `AIVEN_DB_SSL_CA` to the downloaded Aiven CA certificate path so the database certificate and hostname are verified.

For a local smoke-test configuration you can set:

```env
DATABASE_URL=sqlite:///veloragate.db
```

The application will no longer apply MySQL-specific TLS connection arguments to non-MySQL `DATABASE_URL` values.


## Simulated banks

The three simulated bank databases are provisioned from one root SQL file: `setup_simulated_banks.sql`. That script drops and recreates `simulated_bank_a`, `simulated_bank_b` and `simulated_bank_c`, creates all four bank tables in each schema, and inserts the demo bank/customer/account data. No Python seed scripts are required.

Demo bank API credentials are:

- Bank A: `BANKA` / `banka-demo-key` / port `5001`
- Bank B: `BANKB` / `bankb-demo-key` / port `5002`
- Bank C: `BANKC` / `bankc-demo-key` / port `5003`

After running `setup_simulated_banks.sql` in MySQL Workbench, start each service in a separate terminal with `python app.py` from its bank folder. The `.env` files point each service to its own Aiven schema.

## Structure

- `app.py` — application factory, session settings and Blueprint registration
- `boundary/` — Flask routes, sessions, redirects and rendered responses
- `control/` — application business rules, including authentication decisions
- `entity/` — SQLAlchemy entities mapped to database tables
- `database.py` — Flask-SQLAlchemy and database connection setup
- `templates/` — Flask/Jinja HTML
- `static/css/` — homepage and portal styles
- `static/js/` — homepage motion and portal preview interactions
- `static/assets/` — VeloraGate logo
- `test/test_create_account.py` — interactive helper for creating and OTP-verifying a test account
- `schema_merchant_api_keys.sql` — one-time MySQL schema for issued merchant API credentials
- `schema_audit_logs.sql` — one-time MySQL schema for append-only activity history

Merchant registration needs outbound HTTPS access to `data.gov.sg`. If the open-data
service is unavailable, registration stops safely and asks the merchant to try again.
`ACRA_DATASET_ID` can be overridden in `.env` if Data.gov.sg replaces the dataset.

## Security notes

All state-changing Flask forms use CSRF tokens. Passwords and merchant API secrets are hashed with Werkzeug before storage. An API secret is shown only in the response that creates or rotates it; a lost secret must be rotated. Security and account activity is written to the append-only audit history without storing passwords, OTP codes or API secrets. Do not commit `.env`, database passwords, API secrets, CA private material or production secret keys. The included `.gitignore` already excludes `.env`.

Audit records form an HMAC-SHA-256 chain using a purpose-derived key based on
`SECRET_KEY`. Keep `SECRET_KEY` stable and backed up securely: replacing it also
prevents existing audit hashes from being verified. Run
`python scripts/backfill_audit_hashes.py --apply` once after adding the
`previous_hash` and `entry_hash` columns to hash legacy records.
