# Simulated card network

VeloraGate calls this standalone service on port 5004. It routes demonstration
card numbers to Bank A, B or C, authenticates to the selected bank, verifies the
bank's signed response and returns its own signed response to VeloraGate.
Authorisation checks funds but does not debit or reserve them. Settlement is not
implemented.

## Configuration and setup

From the repository root, with the shared virtual environment installed:

```powershell
.\.venv\Scripts\python.exe ".\tools (internal)\setup_card_network.py" --configure-env
.\.venv\Scripts\python.exe ".\tools (internal)\setup_card_network.py" --prepare-network-db
.\.venv\Scripts\python.exe ".\tools (internal)\setup_card_network.py" --prepare-banks
```

The first command creates `card_network/.env`, sets separate gateway-to-network
credentials in `veloragate/.env`, and removes direct-bank settings from VeloraGate.
The network's bank signing keys come from each bank's `.env`. Bank API credentials
default to the documented seeded demo keys; configure `BANK_A_API_KEY`,
`BANK_B_API_KEY` and `BANK_C_API_KEY` in `card_network/.env` if rotated.
No secrets are printed or committed.

The second command creates the dedicated `card_network` schema on the same
Aiven MySQL service configured for VeloraGate, creates the routing and payment
journal tables, and saves the connection in `card_network/.env`. The card
network owns this schema and does not read VeloraGate's tables. Every teammate
should run the command once after configuring `veloragate/.env`; all instances
then use the same shared journal.

The third command verifies bank API credentials, adds the nullable
`card_number_hash` column if missing and associates the following demo cards with
the existing accounts. It preserves balances, accounts, keys and authorisation
history; an existing different card mapping is not overwritten. It expects the
`simulated_bank_details` table provided by the repository's bank setup SQL.
Do not rerun the destructive bank reset SQL to configure this service.

| Demo card | Prefix | Bank | Existing demo account |
|---|---|---|---|
| `4242 4242 4242 4242` | `424242` | BANKA | A10000000001 |
| `5555 5555 5555 4444` | `555555` | BANKB | B20000000001 |
| `4000 0000 0000 0002` | `400000` | BANKC | C30000000001 |

These are project-only test mappings, not real issuer assignments. At the gateway
use a future expiry and a demo three-digit CVC when saving the card. The current
network protocol forwards PAN, amount, currency, transaction reference and
idempotency key; issuer expiry/CVC verification is outside this simulation.

## Run

Start each command in a separate terminal from the repository root:

```powershell
.\.venv\Scripts\python.exe .\simulated_bank_a\app.py
.\.venv\Scripts\python.exe .\simulated_bank_b\app.py
.\.venv\Scripts\python.exe .\simulated_bank_c\app.py
.\.venv\Scripts\python.exe .\card_network\app.py
.\.venv\Scripts\python.exe .\veloragate\app.py
```

Restart already-running bank and gateway processes after these changes. Local
demo traffic uses the `.test` HTTPS names and certificates documented in
`../certificates/README.md`.

## API

- `GET /api/network/health`: public process liveness, not bank readiness.
- `POST /api/network/authorise`: requires `X-Card-Network-Api-Key`.
  JSON fields: `card_number`, `transaction_ref`, `idempotency_key`, `amount`,
  `currency`. The network selects the bank; callers cannot override it.
- `GET /api/network/authorisation/<transaction_ref>`: same authentication;
  looks up the recorded route and checks that bank's persisted authorisation.
- `POST /api/network/accounts/verify`: same authentication; accepts `bank_code`,
  `account_number` and `account_holder_name`, then asks the selected bank whether
  an active matching account exists. It returns a signed result and never returns
  the balance or customer profile.

Responses include `bank_code`, bank-local `authorisation_id`, `transaction_ref`,
canonical `amount`, `currency`, `decision`, `decline_reason`, `message` and
`signature`. The network HMAC covers all response fields except the signature
itself, using sorted compact JSON. The bank signature is checked independently
using that bank's signing key.

The network stores routing metadata and a keyed request fingerprint in its
dedicated shared Aiven schema. It never stores the PAN, CVC or expiry. Keep the
journal and network signing key stable across restarts. A route is recorded
before contacting a bank so a lost response can be looked up. It is not a cache
of approved decisions. Retry an uncertain request using its original references:
changed details return 409, unsupported prefixes 422, and bank failures 502/503
rather than an invented decline or approval.

VeloraGate namespaces merchant idempotency keys using the unique transaction
reference, and stores bank references as `BANKA:123` to distinguish identical
numeric IDs at different banks. Historical payments created before the network
have no network routing journal entry.

## Verification

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s card_network/tests -v
```

Tests start all three actual bank apps with disposable SQLite databases and
exercise HTTP routing, gateway saved-card checkout, signature checks, declines,
authentication, conflicting retries and restart-safe status lookup. No live bank
database is used by this suite.

For an explicit live check of the configured demo databases, run:

```powershell
.\.venv\Scripts\python.exe .\card_network\smoke_test.py
```

This starts temporary local services on unused ports, records one SGD 1
authorisation at each bank, verifies retries and status, checks that all balances
are unchanged and stops those temporary services. It retains the authorisation
records and network routing entries, and does not create gateway transactions.

## Concurrency demonstration

Use the full gateway benchmark documented in the repository's main README. It
exercises VeloraGate, the card network and all three banks, and creates the
corresponding gateway transaction and fraud-assessment records.
