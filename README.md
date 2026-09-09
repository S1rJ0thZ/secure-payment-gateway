# VeloraGate FYP Monorepo

VeloraGate is a Flask application with separate customer, merchant and administrator portals. Account registration, email OTP activation, login, profile updates, password changes and merchant API credential management use the Flask/SQLAlchemy backend. Merchant registration also checks the submitted UEN, registered status and business name against ACRA's monthly open dataset on Data.gov.sg. Payment, reporting and fraud-management screens that do not yet have backend services remain clearly marked preview interactions.

## Run

From the FYP repository root, create the shared virtual environment and install
the VeloraGate dependencies:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\veloragate\requirements.txt
```

Copy `veloragate/.env.example` to `veloragate/.env`, configure the database and
service credentials, and run `tools/schema_payments.sql` once in the Aiven Query
Editor after the existing user, merchant and customer tables exist.

Start VeloraGate from the repository root:

```powershell
.\.venv\Scripts\python.exe .\veloragate\app.py
```

Open http://127.0.0.1:5000

`FLASK_DEBUG` is disabled by default. Enable it only for local development. When the app is served over HTTPS, set `SESSION_COOKIE_SECURE=true`. For Aiven MySQL deployments, set `AIVEN_DB_SSL_CA` to the downloaded Aiven CA certificate path so the database certificate and hostname are verified.

For a local smoke-test configuration you can set:

```env
DATABASE_URL=sqlite:///veloragate.db
```

The application will no longer apply MySQL-specific TLS connection arguments to non-MySQL `DATABASE_URL` values.


## Simulated banks

The three simulated bank databases are provisioned from
`tools/setup_simulated_banks.sql`. That script drops and recreates
`simulated_bank_a`, `simulated_bank_b` and `simulated_bank_c`, creates all four
bank tables in each schema, and inserts the demo bank/customer/account data. No
Python seed scripts are required.

Demo bank API credentials are:

- Bank A: `BANKA` / `banka-demo-key` / port `5001`
- Bank B: `BANKB` / `bankb-demo-key` / port `5002`
- Bank C: `BANKC` / `bankc-demo-key` / port `5003`

After running `tools/setup_simulated_banks.sql` in MySQL Workbench, start each
service from the repository root in a separate terminal:

```powershell
.\.venv\Scripts\python.exe .\simulated_bank_a\app.py
.\.venv\Scripts\python.exe .\simulated_bank_b\app.py
.\.venv\Scripts\python.exe .\simulated_bank_c\app.py
```

Each bank's `.env` points it to its own Aiven schema.

## Structure

- `veloragate/` — main gateway Flask application, configuration, templates and tests
- `veloragate/boundary/` — routes, sessions, redirects and rendered responses
- `veloragate/control/` — application business rules and external-service clients
- `veloragate/entity/` — SQLAlchemy entities mapped to the gateway database
- `external_merchant/` — separate merchant checkout demonstration
- `simulated_bank_a/`, `simulated_bank_b/`, `simulated_bank_c/` — separate bank APIs
- `tools/` — SQL setup/migrations and command-line maintenance utilities
- `.github/` — repository-wide GitHub Actions workflows

Merchant registration needs outbound HTTPS access to `data.gov.sg`. If the open-data
service is unavailable, registration stops safely and asks the merchant to try again.
`ACRA_DATASET_ID` can be overridden in `veloragate/.env` if Data.gov.sg replaces
the dataset.

## Security notes

All state-changing Flask forms use CSRF tokens. Passwords and merchant API secrets are hashed with Werkzeug before storage. An API secret is shown only in the response that creates or rotates it; a lost secret must be rotated. Security and account activity is written to the append-only audit history without storing passwords, OTP codes or API secrets. Do not commit `.env`, database passwords, API secrets, CA private material or production secret keys. The included `.gitignore` already excludes `.env`.

## Hosted card-payment demonstration

The merchant creates `POST /api/v1/payment-intents` with its `X-Client-ID`,
`X-Client-Secret`, and a unique 16–64 character `Idempotency-Key`, then redirects
the browser to the returned `checkout_url`. Card data is entered only at that
gateway route. A customer signs in before confirmation and selects an owned,
masked saved card. New demonstration cards are added only through the customer
portal's **Manage Payment Methods** screen; the gateway stores no CVC and stores
only an encrypted PAN plus an internal token. The current MVP omits fraud
evaluation and rules by design.

Start the selected simulated bank separately after running
`tools/setup_simulated_banks.sql`. For an existing bank database that predates
the card hash column, run `tools/schema_bank_card_hash_migration.sql` first. The
approval test card is `4242 4242 4242 4242`, with any future expiry and any
3-digit CVC. It is a demo identifier only; never enter a real card.

If the gateway's `BANK_API_KEY` is lost or rejected, preserve the demonstration
accounts and authorisation history by rotating just that bank's credential from
the repository root:

```powershell
.\.venv\Scripts\python.exe .\tools\rotate_bank_api_key.py --bank a --bank-code BANKA
```

Copy the one-time `BANK_API_KEY` output into `veloragate/.env` and restart
VeloraGate. Change `--bank` and `--bank-code` together for Bank B or C. Do not
rerun bank setup merely to recover an existing API key.

Audit records form an HMAC-SHA-256 chain using a purpose-derived key based on
`SECRET_KEY`. Keep `veloragate/.env`'s `SECRET_KEY` stable and backed up securely:
replacing it also prevents existing audit hashes from being verified.
