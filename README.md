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

### Run the six-service demo

1. Copy each service's own `.env.example` to `.env` and configure the local settings described below.
2. Prepare disposable MySQL schemas. The gateway's [payment schema](tools%20%28internal%29/schema_payments.sql) assumes the base user, merchant and customer tables already exist. The [bank setup SQL](tools%20%28internal%29/setup_simulated_banks.sql) recreates the three simulated bank schemas and seeds the demo records. Run it only against the disposable database instance.
3. Set up test hostnames and local TLS certificates using the [local TLS guide](certificates/README.md).
4. From the repository root, run the preflight and then start the services.

```powershell
.\.venv\Scripts\python.exe .\start_all_services.py --check
.\.venv\Scripts\python.exe .\start_all_services.py
```

The preflight passed in the configured local checkout. It validates TLS files, hostnames and ports. The full demo startup and a clean database bootstrap still need a fresh-environment check.

## Configuration

Use the service-specific templates for database settings, test service URLs, local TLS paths and demo service credentials. Keep populated environment files and generated private keys local. Use synthetic bank and customer records. The bank setup script already seeds the bank fixtures for the demo. The integration suite provisions its own fixtures automatically.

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
