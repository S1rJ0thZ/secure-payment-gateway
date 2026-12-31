# VeloraGate Secure Payment Gateway

An educational payment gateway that models card authorisation and simulated interbank settlement.

> **Status:** Educational simulation. Use synthetic data only. The team final-year project is the baseline. I’m developing a personal extension.

## Architecture

```text
Customer
   |
Merchant demo --> VeloraGate gateway --> Card network --> Simulated Bank A
                        |                    |        --> Simulated Bank B
                        |                    |        --> Simulated Bank C
                   Gateway DB        Processing state          |
                                                         Bank databases
```

The implemented flow starts at a demo merchant checkout. The gateway handles authorisation and sends payment requests to the card network, which routes to the simulated banks. The settlement flow models debits, credits, reversals and recovery when a response is lost. An asynchronous status worker is planned.

## Implemented in the team project

- Card payment authorisation and simulated interbank settlement.
- Email delivery and one-time password (OTP) flows.
- Merchant application programming interface (API) key rotation with a 24-hour grace period and immediate revocation.
- Bandit static application security testing (SAST) in GitHub Actions.
- Card-network settlement tests across three simulated banks. The team recorded 70 passes across 75 primary system test cases. All 20 payments settled in a separate local simulated concurrency test.

I contributed to the gateway's authorisation and settlement code, the settlement tests, email and OTP flows, merchant key rotation, and Bandit scanning. I authored the system test case register and report, ran the automated suite with AI assistance, and performed selected manual checks and retests.

## Stack and repository

Python, Flask, SQLAlchemy, MySQL for the configured demo databases, SQLite for the isolated integration test fixtures, GitHub Actions and Bandit.

```text
veloragate/                                     Gateway app and system tests
external_merchant/                              Demo merchant checkout
card_network/                                   Routing, settlement and integration tests
simulated_bank_a/, simulated_bank_b/, simulated_bank_c/
                                                Simulated bank services
tools (internal)/                               Database setup and migration utilities
certificates/                                   Local TLS setup notes
.github/workflows/sast-scan.yml                  Bandit workflow
start_all_services.py                           Local service launcher
```

## Quickstart

### Run the integration tests

The repository requirements specify Python 3.11 or later. The local checks below used standard 64-bit CPython 3.14 on Windows. Use a virtual environment with the dependencies in [requirements.txt](requirements.txt).

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m unittest discover -s card_network/tests -v
```

The integration suite starts local test services with disposable SQLite databases. It does not require the demo MySQL databases. The test command passed all **18 tests** on the checked local baseline. Dependency compatibility was checked in the existing environment.

### Run one simulated payment locally

This walkthrough uses Windows PowerShell and a disposable MySQL instance on localhost. The six Python services run on your machine. A TiDB Cloud database can also back the local services. I verified a settled payment on my configured checkout.

#### 1. Install the dependencies and create the local configuration

Use Python 3.11 or newer and a MySQL account that can create and seed the five demo schemas on a dedicated development instance. Run the PowerShell commands from the repository root unless a step says otherwise.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\requirements.txt
.\.venv\Scripts\python.exe -m pip check

$services = @("veloragate", "card_network", "simulated_bank_a",
              "simulated_bank_b", "simulated_bank_c", "external_merchant")
foreach ($service in $services) {
    $envFile = Join-Path $service ".env"
    if (-not (Test-Path -LiteralPath $envFile)) {
        Copy-Item -LiteralPath "$service/.env.example" -Destination $envFile
    }
}
```

Configure the database settings in the copied files.

| File | Local MySQL settings |
| --- | --- |
| `veloragate/.env` | Set `DB_HOST=127.0.0.1`, `DB_PORT=3306`, `DB_NAME=veloragate`, `DB_USERNAME` and `DB_PASSWORD`. |
| `simulated_bank_a/.env`, `simulated_bank_b/.env`, `simulated_bank_c/.env` | Set `BANK_DB_HOST=127.0.0.1`, `BANK_DB_PORT=3306`, `BANK_DB_USER` and `BANK_DB_PASSWORD`. Keep each service's own `BANK_DB_NAME` from its template. |
| `card_network/.env` | The card-network setup command below writes `CARD_NETWORK_DATABASE_URL` for a separate `card_network` schema. |
| `external_merchant/.env` | Keep `VELORAGATE_ENABLED=false` until you issue credentials in the gateway portal. |

Use your actual port if it differs. `DATABASE_URL` and `BANK_DATABASE_URL` take precedence over the corresponding individual settings. Remove any old overrides from your shell and your service files. Remove placeholder CA paths when using the localhost configuration.

Set a fresh `SECRET_KEY` and four distinct vault values in `veloragate/.env`. Run the random-secret command separately for each of `SECRET_KEY`, `CARD_VAULT_FINGERPRINT_KEY`, and `BANK_ACCOUNT_FINGERPRINT_KEY`. Keep the vault values stable across restarts so the app can read saved demo cards and settlement accounts.

```powershell
# A random session or fingerprint secret
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(32))"
# CARD_VAULT_KEY
.\.venv\Scripts\python.exe -c "import base64, secrets; print(base64.b64encode(secrets.token_bytes(32)).decode())"
# BANK_ACCOUNT_VAULT_KEY
.\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

The templates leave generated service keys unset. The card-network configuration command below generates matching keys for the gateway, card network and banks. Keep the public test-fixture API keys supplied by the card-network template. When reusing older `.env` files, remove any literal `replace-with-...` values for the keys the script generates. Keep populated `.env` files and private keys on your machine.

#### 2. Create the databases and seed the fixtures

1. In your SQL client, run [`setup_simulated_banks.sql`](tools%20%28internal%29/setup_simulated_banks.sql) against the disposable database instance. **It drops and recreates `simulated_bank_a`, `simulated_bank_b`, and `simulated_bank_c`.** Skip this reset if the bank fixtures already exist and you want to keep their data.
2. Run [`setup_veloragate.py`](tools%20%28internal%29/setup_veloragate.py) to create the `veloragate` schema if needed, create missing tables and seed the demo buyer, merchant, admin and card payment method. Confirm the printed database host and schema by typing `veloragate`. Choose a separate local password at each new-account prompt. Reruns keep existing passwords and rows. If your database user cannot create schemas, create `veloragate` in your SQL client first and run the seed without a bootstrap schema.
3. Run the card-network setup. `--configure-env` wires the local URLs and matching credentials, `--prepare-network-db` creates the `card_network` journal, and `--prepare-banks` checks and prepares the existing bank fixtures.

```powershell
# Seed the gateway schema
.\.venv\Scripts\python.exe ".\tools (internal)\setup_veloragate.py"
# Run after the gateway and simulated bank setup
.\.venv\Scripts\python.exe ".\tools (internal)\setup_card_network.py" --configure-env --prepare-network-db --prepare-banks
```

**TiDB Cloud.** Use a disposable cluster and copy its settings into the gateway and **all three** bank files. Keep the five schema names in the templates. Set the gateway's `DB_SSL_CA` and each bank's `BANK_DB_SSL_CA` to an absolute path to the provider-trusted CA bundle. The card-network setup copies the gateway CA into `CARD_NETWORK_DB_SSL_CA`. If the provider requires an existing database name for the schema-creation connection, add `--original-db-name YOUR_EXISTING_SCHEMA` to each Python setup command. The original schema is only the connection's starting point. Verify that the account can create the new schema.

#### 3. Configure development HTTPS and start the services

Generate the local certificates and follow the [local TLS guide](certificates/README.md) to map the six `.test` hostnames to loopback and trust the generated **public root certificate**. The local service CA and the database provider's CA are separate.

```powershell
.\.venv\Scripts\python.exe ".\tools (internal)\generate_local_tls.py"
.\.venv\Scripts\python.exe .\start_all_services.py --check
.\.venv\Scripts\python.exe .\start_all_services.py
```

Wait for **All services are running**. The preflight checks local certificates, hostnames and ports. A successful database-backed login is a separate check. Use the checked-in model for the public demo. Leave private model download settings unset. Keep this demo on a trusted development machine and avoid exposing its service ports externally.

#### 4. Verify the settlement account and connect the test store

1. Open <https://veloragate.test:5000/login> and sign in as `merchant@demo.test`. Open **Settlement Account**.
2. Select **Simulated Bank B**, enter **`B20000000002`** and account holder **Chloe Wong**, then select **Verify and Save Account**. Wait for the saved account to appear. This is the receiver in the seeded Bank B fixtures.
3. Open **API Credentials** and generate a credential. Copy the client ID and the secret shown by the portal into `external_merchant/.env` as `VELORAGATE_CLIENT_ID` and `VELORAGATE_CLIENT_SECRET`. Set `VELORAGATE_ENABLED=true` and keep `PAYMENT_GATEWAY_URL=https://veloragate.test:5000/api/v1/payment-intents`. See the [test store configuration](external_merchant/README.md).
4. Stop the launcher with **Ctrl+C** and run it again so the test store loads the updated settings.

#### 5. Pay once as the demo buyer

1. Sign out of the merchant portal and sign in to VeloraGate as `buyer@demo.test`. Under **Manage Payment Methods**, add the synthetic Bank A card **`4242 4242 4242 4242`** with a future expiry and a test CVC such as `123`.
2. Open <https://merchant.test:8000>, add one **Mock Wireless Headphone** (SGD 39.90), proceed to checkout and choose **Pay with VeloraGate**. Select the saved Bank A card and confirm the payment. If the demo configuration requests an OTP, use a test inbox configured for that buyer and finish the verification flow.
3. Look for **Approved** and **Payment settled.** Save the payment reference for your demo and click **Return to merchant** to see the status from the store. The expected result is authorisation `approved` and settlement `settled`. The payment moves simulated funds from the Bank A payer to the Bank B receiver.

If settlement verification says the bank cannot verify the account right now, check the card-network and Bank B logs. A healthy Bank B web endpoint can still return an authentication error when its own database is unreachable. Check `simulated_bank_b/.env` for a stale host or an overriding `BANK_DATABASE_URL`, then check that its seeded API key matches the card-network configuration. If you changed the `.env` files, restart the services before retrying.

## Security and testing

- The [Bandit workflow](.github/workflows/sast-scan.yml) checks Python code in GitHub Actions. The [local TLS guide](certificates/README.md) explains trust configuration for the demo.
- The recorded team system test cycle combined automated and manual checks. The team logged 70 passes and 5 failures across 75 primary cases. Login protection passed its recorded retest. Other validation, session and performance findings remained open at report time.
- The 20-payment concurrency result was measured in a local simulation. Individual responses missed the report's five-second target.
- The current 18-test integration check is a separate run. It covers routing, settlement and recovery behaviour using test services.

## Limitations and roadmap

**In progress:** Personal extension exploring asynchronous payment status and batch payments.

**Planned:** Docker Compose setup, asynchronous status worker, further hardening and documented retests, and an evaluation of a short-lived AWS demo.

The verified baseline uses separate Python services. Kafka messaging, a C rewrite, a React rewrite, full distributed saga orchestration and an AWS deployment are outside that baseline. Public threat-model and assessment artefacts are pending verification.

## Development note

The final-year project was a team effort with AI agent assistance. My contributions and test responsibilities are described above. I’m using this public repository for my personal extension, starting from the team baseline.

[Selected UOW coursework](https://github.com/S1rJ0thZ/uow-assignments)
