# VeloraGate FYP Monorepo

VeloraGate is a Flask application with separate customer, merchant and administrator portals. Account registration, email OTP activation, login, profile updates, password changes and merchant API credential management use the Flask/SQLAlchemy backend. Merchant registration also checks the submitted UEN, registered status and business name against ACRA's monthly open dataset on Data.gov.sg. Payment, reporting and fraud-management screens that do not yet have backend services remain clearly marked preview interactions.

## Run

Use standard **64-bit Python 3.14** for the Windows setup below. The code requires
Python 3.11 or newer (`datetime.UTC` is used); other Python versions have not been
validated with this dependency update.
XGBoost also needs the Microsoft Visual C++ Redistributable on Windows; see its
[installation guide](https://xgboost.readthedocs.io/en/stable/install.html).

From the FYP repository root, create the shared virtual environment and install
the dependencies for all six services, maintenance scripts and fraud-model
training/export:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r .\requirements.txt
.\.venv\Scripts\python.exe -m pip check
```

Use `.\.venv\Scripts\python.exe` both to install packages and to run scripts, and
select that interpreter in your IDE. If your existing environment is named `venv`,
substitute `venv` for `.venv` in these commands. This avoids installing a package
into a different Python environment from the one running the application.

`requirements.txt` declares directly used packages, including SQLAlchemy,
Werkzeug and NumPy, plus `tzdata` for Singapore timezone conversion on Windows
and `openpyxl` for the training script's Excel export. Pip installs their
transitive dependencies automatically. The scikit-learn and XGBoost versions
remain pinned for saved-model compatibility; upgrade those only alongside model
validation or retraining. See the [scikit-learn persistence guidance](https://scikit-learn.org/stable/model_persistence.html)
and [Python timezone documentation](https://docs.python.org/3/library/zoneinfo.html#data-sources).

PyKCS11 covers the standalone `veloragate/control/hsm_interface.py` module; none
of the six services currently imports it. Using an HSM also requires its vendor
PKCS#11 DLL/shared library, token and PIN. That module currently imports
`xxlimited`, a CPython example extension that is absent from some Python builds;
this is a separate code issue, not a missing pip package.

The application's existing Python tests use the standard-library `unittest`
runner or standalone scripts.

Copy `veloragate/.env.example` to `veloragate/.env`, configure the database and
service credentials, and run `tools (internal)/schema_payments.sql` once in the Aiven Query
Editor after the existing user, merchant and customer tables exist.

Start VeloraGate from the repository root:

```powershell
.\.venv\Scripts\python.exe .\veloragate\app.py
```

To start all six local services together instead, run:

```powershell
.\.venv\Scripts\python.exe .\start_all_services.py
```

Press `Ctrl+C` in that terminal to stop every service.

To use the same fraud model as Render locally, set `FRAUD_MODEL_ASSET_URL` and
`FRAUD_MODEL_SHA256` in `veloragate/.env` to the gateway's configured release
asset API URL and checksum. Set `GITHUB_MODEL_TOKEN` to your own token with
read access to the model repository's Contents. Both local start commands
verify the release bundle before serving requests. The gateway caches it by
checksum in `machine_learning/models/`, so later starts can reuse it without
contacting GitHub. When an asset URL is set, the release bundle takes priority
over `FRAUD_MODEL_PATH`. Leave the URL unset to use your own local bundle.

Open https://veloragate.test:5000 after completing the local TLS setup in
`certificates/README.md`.

`FLASK_DEBUG` is disabled by default. Enable it only for local development. When the app is served over HTTPS, set `SESSION_COOKIE_SECURE=true`. Authenticated browser sessions use a 30-minute idle timeout by default (`SESSION_IDLE_TIMEOUT_SECONDS=1800`). Remember me only keeps the cookie after the browser closes; it does not bypass the idle timeout, and the existing 30-day session lifetime remains an absolute maximum. For Aiven MySQL deployments, set `AIVEN_DB_SSL_CA` to the downloaded Aiven CA certificate path so the database certificate and hostname are verified.

For a local smoke-test configuration you can set:

```env
DATABASE_URL=sqlite:///veloragate.db
```

The application will no longer apply MySQL-specific TLS connection arguments to non-MySQL `DATABASE_URL` values.


## Simulated banks

The three simulated bank databases are provisioned from
`tools (internal)/setup_simulated_banks.sql`. That script drops and recreates
`simulated_bank_a`, `simulated_bank_b` and `simulated_bank_c`, creates all four
bank tables in each schema, and inserts the demo bank/customer/account data. No
Python seed scripts are required.

Demo bank API credentials are:

- Bank A: `BANKA` / `banka-demo-key` / port `5001`
- Bank B: `BANKB` / `bankb-demo-key` / port `5002`
- Bank C: `BANKC` / `bankc-demo-key` / port `5003`

After running `tools (internal)/setup_simulated_banks.sql` in MySQL Workbench, start each
service from the repository root in a separate terminal:

```powershell
.\.venv\Scripts\python.exe .\simulated_bank_a\app.py
.\.venv\Scripts\python.exe .\simulated_bank_b\app.py
.\.venv\Scripts\python.exe .\simulated_bank_c\app.py
```

Each bank's `.env` points it to its own Aiven schema.

Each simulated-bank database represents exactly one bank. Its singleton
`simulated_bank_details` row is keyed by `bank_code` (`BANKA`, `BANKB` or
`BANKC`). Customer, account and authorisation rows therefore do not contain a
redundant `bank_id`. Existing older schemas can be upgraded without resetting
data by running:

```powershell
.\.venv\Scripts\python.exe ".\tools (internal)\migrate_remove_bank_id.py"
```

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

Start all three simulated banks and the external card network before confirming
payments. Follow [the card-network setup guide](card_network/README.md) to add the
missing card-hash column and demo mappings without resetting bank data. The Bank A
approval test card is `4242 4242 4242 4242`, with any future expiry and any
3-digit CVC. The guide also lists Bank B and C cards. Use demo cards only.

### Gateway concurrency demonstration

After starting all services, the following live benchmark compares one complete
VeloraGate payment with 100 payments processed using 10 concurrent workers:

```powershell
.\.venv\Scripts\python.exe .\veloragate\benchmark_gateway_concurrency.py
```

This is the project's concurrency benchmark. It creates authenticated merchant
payment intents and submits the hosted-checkout confirmation endpoint, so it
includes gateway transaction persistence, vaulted-card resolution, persisted
fraud assessments, card-network routing and bank settlement. The tool
idempotently adds the three documented demo cards to an existing active demo
customer and never stores CVCs or prints PANs or credentials. During execution,
each worker prints intent creation, fraud decision, bank authorisation,
settlement and completion progress before the aggregate timing summary.

Bank API credentials now belong in `card_network/.env`, under `BANK_A_API_KEY`,
`BANK_B_API_KEY` and `BANK_C_API_KEY`. If a bank credential is rotated, update its
network setting and restart the network. VeloraGate has separate
`CARD_NETWORK_API_KEY` and `CARD_NETWORK_SIGNING_KEY` settings that must match the
network. Do not rerun the destructive bank setup SQL to recover an API key.

Audit records form an HMAC-SHA-256 chain using a purpose-derived key based on
`SECRET_KEY`. Keep `veloragate/.env`'s `SECRET_KEY` stable and backed up securely:
replacing it also prevents existing audit hashes from being verified.

Merchants add their settlement account from **Settlement Account** in the portal.
VeloraGate asks the card-network service to verify the selected bank, account
number and holder name before saving it. The database stores an encrypted account
number, a keyed fingerprint and the masked last four digits. Generating or
rotating merchant API credentials is blocked until a verified default settlement
account exists; credentials that already exist are not revoked.

For an existing gateway database, create the account table and local vault keys:

```powershell
.\.venv\Scripts\python.exe ".\tools (internal)\migrate_merchant_bank_accounts.py" --apply
```

Add the required customer birth date used for fraud-model age calculation:

```powershell
.\.venv\Scripts\python.exe ".\tools (internal)\migrate_customer_birth_dates.py" --apply
```

The migration preserves existing values and assigns adult demo birth dates only
to customers that do not already have one.


## External card network

VeloraGate now sends authorisation and status requests through the standalone
`card_network` service (port 5004). Bank credentials and demo prefix routing live
in `card_network/.env`; VeloraGate holds only its network credentials. The previous
hardcoded checkout approval has been removed. All three banks check funds and
return signed decisions without deducting or reserving balances.

See [card_network/README.md](card_network/README.md) for the non-destructive setup,
six-service startup commands, demo cards and integration tests. Each teammate
should run `tools (internal)/setup_card_network.py --prepare-network-db` once to
point their card-network service at the shared, dedicated Aiven schema. Run
`--prepare-banks` after a fresh bank reset SQL installation to associate the demo
cards with existing accounts.

## Settlement metadata

The gateway `transactions` table keeps authorisation `status` separate from
`settlement_status` (`not_started`, `pending`, `settled`, `failed`). It also stores
nullable `settlement_ref`, `settled_at` and `settlement_failure_code` fields.
New and migrated payments default to `not_started`; authorisation does not change
these fields. A settlement service is not implemented yet.

For an existing gateway database, apply the additive migration from the repository
root (or omit `--apply` to inspect only):

```powershell
.\.venv\Scripts\python.exe ".\tools (internal)\migrate_settlement_fields.py" --apply
```

The migration preserves transaction records and can be rerun safely. Fresh
installations include the fields in `tools (internal)/schema_payments.sql`.
