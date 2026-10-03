"""Route authorisation messages over HTTP; never hold funds or persist PANs."""

import hashlib
import hmac
import json
import uuid
import re

from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlparse
from datetime import datetime, timezone


import sqlite3
from contextlib import closing

import requests

REF = re.compile(r"^[A-Za-z0-9_-]{6,64}$")
_MAX_AMOUNT = Decimal("999999.99")


# Define special exception class
class NetworkError(Exception):
    def __init__(self, code, message, status):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status



# Helper functions

# Sign the payload before replying to gateway
def signature(body, secret):
    # Convert dictionary to JSON format:
    #   json.dump(pyDict)   --> Write to stdout (dump similar to hexdump)
    #
    #   json.dumps(pyDict, sort_keys, ensure_ascii)  -->   Write to a string object (dump string)
    #       * sort_keys -->    Sort dictionary keys alphabetically
    #       * ensure_ascii  --> Escape non-ascii chars
    #       * separator=(',', ':')  --> Remove whitespaces from ', ' and ': '
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)

    # Create new secret
    #   hmac.new(key, msg=None, hashingAlgo)
    #       * key (bytes obj)
    #       * msg (bytes obj)
    #   hexdigest() --> Convert from raw binary (0s and 1s) to hexadecimal format
    return hmac.new(secret.encode(), encoded.encode(), hashlib.sha256).hexdigest()


# Verify bank response signature
def verify_bank_signature(bank_signature: str, secret_key: str, *args: list) -> bool:
    '''
    Verify the bank's signature to payload was not altered in transit
    '''
    # Concat the data string to check against
    data_string: str = "|".join([value for value in args])

    # Recompute the signature using the bank's provided symmetric key (By right should be bank's public key)
    expected = hmac.new(secret_key.encode(), data_string.encode(), hashlib.sha256).hexdigest()

    return hmac.compare_digest(expected.encode(), bank_signature.encode())      # Verify the bank's signature


# Validate amount
def amount_text(value):
    try:
        value = Decimal(str(value))     # Transform amount to float

        # Check value is finite and between a valid range
        if not value.is_finite() or not 0 < value <= _MAX_AMOUNT:
            raise ValueError

        # Ensure value is a 2 decimal value
        rounded = value.quantize(Decimal("0.01"))
        if value != rounded:
            raise ValueError

        return format(rounded, ".2f")

    except (InvalidOperation, ValueError, TypeError):
        raise NetworkError("invalid_amount", "Amount must be positive, at most 999999.99, with at most two decimal places.", 400)





# Network Service class
class NetworkService:
    def __init__(self, config):
        # Define attributes
        self.secret : str = config["NETWORK_SIGNING_KEY"] # Secret (Used to sign transactions)
        self.banks : dict = config["BANKS"]                # Dictionary of bank details
        self.journal : str = config["NETWORK_JOURNAL"]    # Path to journal

        # If card network API keys not setup
        if not config["NETWORK_API_KEY"] or not self.secret:
            raise RuntimeError("Configure CARD_NETWORK_API_KEY and CARD_NETWORK_SIGNING_KEY.")

        self.routes = {}    # card_prefix: bank_code

        for code, bank in self.banks.items():
            # Define URL for each bank
            url = urlparse(bank["url"])

            # Check if using HTTP, if URL exists, or if the username/password exists in the URL
            if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password:
                raise RuntimeError(f"Invalid API URL for {code}.")

            # Check if keys exist
            if not bank["api_key"] or not bank["signing_key"]:
                raise RuntimeError(f"Configure API and signing keys for {code}.")

            # Check card prefix for correct routing
            for prefix in bank["prefixes"]:
                prefix = prefix.strip()     # Remove whitespaces from prefix
                # Regex check to ensure prefix is between 6 OR 8 digits
                if not re.fullmatch(r"[0-9]{6}|[0-9]{8}", prefix) or prefix in self.routes:
                    raise RuntimeError("Card prefixes must be unique 6 or 8 digit values.")

                # Map card prefixes to the Bank code
                self.routes[prefix] = code

        # Instantiate routing journal
        Path(self.journal).parent.mkdir(parents=True, exist_ok=True)        # Create directory (if already exists, fail silently)

        # Lock the database when modifying + Close connection even if update fails
        #
        # OLD statement:    with closing(sqlite3.connect(self.journal)) as conn, conn:
        #       with closing()    --> Ensure .close() is called after existing 'with' block (third party library may not have __enter__ and __exit__ for 'with' context manager to work)
        #           * conn.rollback() may not be called so need second context manager for commit / rollback operations
        conn = self._journal_connection()

        try:
            # Handle commits and rollbacks in the event database commit failed
            with conn:
                conn.execute("""CREATE TABLE IF NOT EXISTS routing_requests (
                    transaction_ref TEXT PRIMARY KEY NOT NULL,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    request_hash TEXT NOT NULL,
                    issuer_bank_code TEXT NOT NULL,
                    acquirer_bank_code TEXT NOT NULL,
                    acquirer_account_number TEXT NOT NULL,
                    amount TEXT NOT NULL,
                    currency TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )""")

                conn.execute("""CREATE TABLE IF NOT EXISTS payments (
                    transaction_ref TEXT PRIMARY KEY NOT NULL,
                    authorisation_id INTEGER,
                    authorisation_decision TEXT
                        CHECK (authorisation_decision IN ('approved', 'declined')),
                    decline_reason TEXT,
                    settlement_ref TEXT UNIQUE,
                    phase TEXT NOT NULL DEFAULT 'authorisation_pending',
                    debit_id INTEGER,
                    credit_id INTEGER,
                    reversal_id INTEGER,
                    settlement_failure_code TEXT,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    CONSTRAINT fk_payments_transaction_ref
                        FOREIGN KEY (transaction_ref)
                        refERENCES routing_requests(transaction_ref)
                        ON DELETE RESTRICT
                )""")
                # Existing development journals are migrated without removing requests.
                columns = {row[1] for row in conn.execute("PRAGMA table_info(payments)")}
                for name, data_type in (
                    ("decline_reason", "TEXT"), ("debit_id", "INTEGER"),
                    ("credit_id", "INTEGER"), ("reversal_id", "INTEGER"),
                    ("settlement_failure_code", "TEXT"),
                ):
                    if name not in columns:
                        conn.execute(f"ALTER TABLE payments ADD COLUMN {name} {data_type}")
        finally:
            conn.close()    # Close the connection regardless of whether update succeeded of failed




    # Private Methods

    # Connect to the journal
    def _journal_connection(self):
        """Open a journal connection with its foreign keys enforced."""
        conn = sqlite3.connect(self.journal, timeout=10)

        conn.execute("PRAGMA foreign_keys = ON")    # Ensure foreign keys constraints are enforced

        conn.row_factory = sqlite3.Row  # Return only a list of dictionaries, not default (tuples)

        return conn


    # Check PAN prefix and route accordingly
    def _route(self, pan:str):
        # Iterate through card routes (Sorted by length of card prefix)
        for prefix in sorted(self.routes, key=len, reverse=True):
            # Check PAN's prefix and return the correct Bank code
            if pan.startswith(prefix):
                return self.routes[prefix]

        # Raise an error if the card is not recognized
        raise NetworkError("unsupported_card", "No simulated bank is configured for this card prefix.", 422)


    # Store the transaction into the database
    def _remember(self, payload, code):
        # Keyed digest binds retries to the exact payment without storing PANs.
        digest = signature(payload, self.secret)    # Sign the payload
        # Turn payload into DB Row values
        values = (
            payload["transaction_ref"], payload["idempotency_key"], digest,
            code, payload["acquirer_bank_code"], payload["acquirer_account_number"],
            payload["amount"], payload["currency"],
        )

        # Insert new transaction into the transaction_journal
        try:
            # Use 2 context windows to ensure:
            #   * Commit/Rollbacks
            #   * Closed connection no matter what
            with closing(self._journal_connection()) as conn:
                with conn:
                    # Store routing requests
                    conn.execute("""
                        INSERT OR IGNORE
                        INTO routing_requests
                        (transaction_ref, idempotency_key, request_hash, issuer_bank_code,
                         acquirer_bank_code, acquirer_account_number, amount, currency)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)""", values)

                    # Select all duplicate transactions (same transaction_ref OR same idempotency_key)
                    #   conn.execute(SQL_statement) --> Returns cursor object
                    #   fetchall()  --> Returns a list of tuples (Each tuple is 1 row)
                    saved = conn.execute("""
                        SELECT transaction_ref, idempotency_key, request_hash,
                        issuer_bank_code, acquirer_bank_code, acquirer_account_number,
                        amount, currency FROM routing_requests
                        WHERE transaction_ref = ? OR idempotency_key = ?""", values[:2]).fetchall()

                    # Idempotency check:    If duplicate exists OR transaction with wrong values exists
                    if len(saved) != 1 or tuple(saved[0]) != values:
                        raise NetworkError("idempotency_conflict", "This reference or idempotency key belongs to a different payment.", 409)

                    # Store payments
                    conn.execute("""
                        INSERT OR IGNORE
                        INTO payments (transaction_ref)
                        VALUES(?)""", (values[0],))

        except sqlite3.Error:
            raise NetworkError("journal_unavailable", "The card network could not record the request. Please retry later.", 503)


    # Call the specific bank's API
    def _bank_call(self, code:str, method:str, path:str, payload:dict=None):
        # Get the bank's details from the bank code
        bank = self.banks[code]

        # Send request with API keys in headers
        try:
            response = requests.request(
                method, bank["url"].rstrip("/") + path,
                headers={"X-Bank-Code": code, "X-Bank-Api-Key": bank["api_key"]},
                json=payload, timeout=(3, 10), allow_redirects=False,
            )
        except requests.RequestException:
            raise NetworkError("bank_unavailable", "The bank result is unknown. Retry with the same references or check status.", 503)

        # Check HTTP response codes and method
        if response.status_code == 404 and method == "GET":
            raise NetworkError("bank_record_not_found", "The bank has no record of this operation yet.", 404)
        if response.status_code >= 500:
            raise NetworkError("bank_unavailable", "The bank result is unknown. Retry with the same references.", 503)
        if response.status_code == 409:
            raise NetworkError("bank_conflict", "The bank rejected an inconsistent operation key.", 502)
        if response.status_code != 200:
            raise NetworkError("bank_rejected_request", "The bank could not process the network request.", 502)

        # Convert JSON body to Python dictionary
        try:
            body = response.json()
        except ValueError:
            raise NetworkError("invalid_bank_response", "The bank returned an unreadable response.", 502)

        # Sanity check that body is python dictonary
        if not isinstance(body, dict):
            raise NetworkError("invalid_bank_response", "The bank returned an invalid response.", 502)
        return body


    # Validate payloads from gateway + Prepare bank's payload
    def _validate_gateway_payload(self, payload : dict) -> dict:
        # Check payload that payload type is a dictonary
        if not isinstance(payload, dict):
            raise NetworkError("invalid_request", "A JSON object is required.", 400)

        # Get PAN and check that it is a 13 - 16 digits string
        pan = payload.get("card_number")
        if not isinstance(pan, str) or not re.fullmatch(r"[0-9]{13,19}", pan):
            raise NetworkError("invalid_card", "A demo card number is required.", 400)

        # Get both tranasaction ref and idempotency keys and validate values
        for field in ["transaction_ref", "idempotency_key"]:
            if not isinstance(payload.get(field), str) or not REF.fullmatch(payload[field]):
                raise NetworkError("invalid_request", f"A valid {field} is required.", 400)

        # Get the bank code and check that it exists in the routing dictionary
        acquirer_bank_code = payload.get('acquirer_bank_code')
        if not isinstance(acquirer_bank_code, str) or acquirer_bank_code not in list(self.banks.keys()):
            raise NetworkError("invalid_request", f"A valid bank code is required", 400)

        acquirer_account_number = payload.get('acquirer_account_number')
        if (not isinstance(acquirer_account_number, str)
                or not re.fullmatch(r"[A-Za-z0-9-]{4,34}", acquirer_account_number.strip())):
            raise NetworkError("invalid_request", f"A valid account number is required", 400)

        # Get currency (Default is SGD) and validate
        currency = payload.get("currency", "SGD")
        if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
            raise NetworkError("invalid_currency", "Currency must be three uppercase letters.", 400)

        # Format payload to be sent
        routing_request = {"card_number": pan, "transaction_ref": payload["transaction_ref"], "idempotency_key": payload["idempotency_key"],
                        "acquirer_bank_code": acquirer_bank_code, "acquirer_account_number": acquirer_account_number.strip().upper(),
                        "amount": amount_text(payload.get("amount")), "currency": currency}

        return routing_request


    # Verify bank's response  (NO MORE: Prepare veloragate's response payload)
    def _verified_authorise_result(self, code: str, body:dict, ref: str, amount: Decimal, currency: str) -> dict:
        # Retreive variable from body (dictionary)
        decision: str = body.get("decision")            # decision: (approved / declined) from the bank
        bank_signature: str = body.get("signature")     # Bank's signature
        auth_id: int = body.get("authorisation_id")     # authorisation id
        amount = amount_text(amount)

        # Verify bank's return result data fields
        if (decision not in ("approved", "declined")
                or body.get("transaction_ref") != ref
                or type(auth_id) is not int or auth_id <= 0
                or not isinstance(bank_signature, str)
                or (body.get("decline_reason") is not None and not isinstance(body["decline_reason"], str))):
            raise NetworkError("invalid_bank_response", "The bank response does not match this payment.", 502)

        # Recompute the signature using the bank's provided symmetric key (By right should be bank's public key)
        valid = verify_bank_signature(bank_signature, self.banks[code]['signing_key'], ref, amount, currency, decision)

        if not valid:
            raise NetworkError("invalid_bank_signature", "The bank response failed integrity verification.", 502)

        # Return the verified authorisation result
        result = {
            "transaction_ref": ref, "bank_code": code, "amount": amount,
            "currency": currency, "decision": decision,
            "authorisation_id": auth_id, "decline_reason": body.get("decline_reason"),
            "message": "Payment approved." if decision == "approved" else "Payment declined.",
        }

        return result


    def _load_payment(self, ref: str):
        try:
            with closing(self._journal_connection()) as conn:
                row = conn.execute("""
                    SELECT r.transaction_ref, r.issuer_bank_code, r.acquirer_bank_code,
                           r.acquirer_account_number, r.amount, r.currency,
                           p.authorisation_id, p.authorisation_decision,
                           p.decline_reason, p.settlement_ref, p.phase,
                           p.debit_id, p.credit_id, p.reversal_id,
                           p.settlement_failure_code
                    FROM routing_requests AS r JOIN payments AS p
                      ON p.transaction_ref = r.transaction_ref
                    WHERE r.transaction_ref = ?""", (ref,)).fetchone()
        except sqlite3.Error as exc:
            raise NetworkError("journal_unavailable", "The card network journal is unavailable.", 503) from exc
        if row is None:
            raise NetworkError("payment_not_found", "No payment has this transaction reference.", 404)
        return row

    def _advance(self, ref: str, phases: tuple[str, ...], next_phase: str, **fields) -> bool:
        allowed = {"authorisation_id", "authorisation_decision", "decline_reason",
                   "settlement_ref", "debit_id", "credit_id", "reversal_id",
                   "settlement_failure_code"}
        if not phases or set(fields) - allowed:
            raise ValueError("Invalid payment transition")
        changes = {"phase": next_phase, "updated_at": datetime.now(timezone.utc).isoformat(), **fields}
        assignments = ", ".join(f'"{name}" = ?' for name in changes)
        placeholders = ", ".join("?" for _ in phases)
        sql = f"UPDATE payments SET {assignments} WHERE transaction_ref = ? AND phase IN ({placeholders})"
        try:
            with closing(self._journal_connection()) as conn:
                with conn:
                    updated = conn.execute(sql, (*changes.values(), ref, *phases))
                    return updated.rowcount == 1
        except sqlite3.Error as exc:
            raise NetworkError("journal_unavailable", "The card network could not record a payment phase.", 503) from exc

    def _signed_payment(self, row) -> dict:
        phase = row["phase"]
        if phase == "settled":
            payment_status, settlement_status, message = "approved", "settled", "Payment settled."
        elif phase == "authorisation_declined":
            payment_status, settlement_status, message = "declined", "not_started", "Authorisation declined."
        elif phase in {"debit_declined", "reversed"}:
            payment_status, settlement_status, message = "declined", "failed", "Settlement failed."
        else:
            payment_status, settlement_status, message = "pending", "pending", "Payment outcome is pending reconciliation."
        body = dict(
            transaction_ref=row["transaction_ref"],
            bank_code=row["issuer_bank_code"],
            authorisation_id=row["authorisation_id"],
            authorisation_decision=row["authorisation_decision"] or "unknown",
            decline_reason=row["decline_reason"],
            payment_status=payment_status,
            settlement_ref=row["settlement_ref"],
            settlement_status=settlement_status,
            settlement_failure_code=row["settlement_failure_code"],
            amount=row["amount"], currency=row["currency"], message=message,
        )
        body["signature"] = signature(body, self.secret)
        return body

    def _verified_settlement_result(self, code: str, body: dict, *, action: str,
                                    operation_key: str, settlement_ref: str,
                                    amount: str, currency: str,
                                    authorisation_id: int | None = None,
                                    debit_id: int | None = None,
                                    account_number: str | None = None) -> dict:
        if not isinstance(body, dict):
            raise NetworkError("invalid_bank_response", "The bank returned an invalid result.", 502)
        supplied = body.get("signature")
        unsigned = {key: value for key, value in body.items() if key != "signature"}
        if (not isinstance(supplied, str)
                or not hmac.compare_digest(signature(unsigned, self.banks[code]["signing_key"]), supplied)):
            raise NetworkError("invalid_bank_signature", "The bank settlement signature is invalid.", 502)
        if (body.get("action") != action or body.get("status") not in {"completed", "declined"}
                or body.get("operation_key") != operation_key
                or body.get("settlement_ref") != settlement_ref
                or body.get("amount") != amount or body.get("currency") != currency
                or (authorisation_id is not None and body.get("authorisation_id") != authorisation_id)
                or (debit_id is not None and body.get("debit_id") != debit_id)
                or body.get("account_number") != account_number
                or (body.get("status") == "completed" and
                    (type(body.get("operation_id")) is not int or body["operation_id"] <= 0))
                or (action == "debit" and body.get("status") == "completed" and
                    body.get("debit_id") != body.get("operation_id"))
                or (body.get("status") == "declined" and not isinstance(body.get("reason_code"), str))):
            raise NetworkError("invalid_bank_response", "The bank result does not match the payment.", 502)
        return body

    def _bank_operation(self, code: str, path: str, payload: dict, *, action: str,
                        operation_key: str, settlement_ref: str, amount: str,
                        currency: str, authorisation_id: int | None = None,
                        debit_id: int | None = None,
                        account_number: str | None = None) -> dict | None:
        """Retry the same key; a missing status record is not a final outcome."""
        for attempt in range(2):
            try:
                body = self._bank_call(code, "POST", path, payload)
            except NetworkError as exc:
                if exc.code != "bank_unavailable":
                    raise
                try:
                    body = self._bank_call(code, "GET", f"{path}/{operation_key}")
                except NetworkError as lookup_error:
                    if lookup_error.code == "bank_record_not_found" and attempt == 0:
                        continue
                    if lookup_error.code in {"bank_record_not_found", "bank_unavailable"}:
                        return None
                    raise
            return self._verified_settlement_result(
                code, body, action=action, operation_key=operation_key,
                settlement_ref=settlement_ref, amount=amount, currency=currency,
                authorisation_id=authorisation_id, debit_id=debit_id,
                account_number=account_number)
        return None

    def _resume_payment(self, ref: str) -> dict:
        for _ in range(6):
            row = self._load_payment(ref)
            phase, settlement_ref = row["phase"], row["settlement_ref"]
            if phase not in {"debit_pending", "credit_pending", "reversal_pending"}:
                return self._signed_payment(row)
            if not settlement_ref or row["authorisation_id"] is None:
                raise NetworkError("journal_inconsistent", "The payment is missing its settlement reference.", 503)
            amount, currency = row["amount"], row["currency"]
            if phase == "debit_pending":
                key = f"{settlement_ref}-debit"
                result = self._bank_operation(
                    row["issuer_bank_code"], "/accounts/debits",
                    dict(debit_op_key=key, settlement_ref=settlement_ref,
                         authorisation_id=row["authorisation_id"], amount=amount,
                         currency=currency), action="debit", operation_key=key,
                    settlement_ref=settlement_ref, amount=amount, currency=currency,
                    authorisation_id=row["authorisation_id"])
                if result is None:
                    return self._signed_payment(self._load_payment(ref))
                if result["status"] == "declined":
                    self._advance(ref, (phase,), "debit_declined",
                                  settlement_failure_code=result["reason_code"])
                else:
                    self._advance(ref, (phase,), "credit_pending", debit_id=result["debit_id"])
            elif phase == "credit_pending":
                key = f"{settlement_ref}-credit"
                result = self._bank_operation(
                    row["acquirer_bank_code"], "/accounts/credits",
                    dict(credit_op_key=key, settlement_ref=settlement_ref,
                         acquirer_account_number=row["acquirer_account_number"],
                         amount=amount, currency=currency), action="credit",
                    operation_key=key, settlement_ref=settlement_ref,
                    amount=amount, currency=currency,
                    account_number=row["acquirer_account_number"])
                if result is None:
                    return self._signed_payment(self._load_payment(ref))
                if result["status"] == "declined":
                    self._advance(ref, (phase,), "reversal_pending",
                                  settlement_failure_code=result["reason_code"])
                else:
                    self._advance(ref, (phase,), "settled", credit_id=result["operation_id"])
            else:
                if row["debit_id"] is None:
                    raise NetworkError("journal_inconsistent", "The issuer debit reference is missing.", 503)
                key = f"{settlement_ref}-reversal"
                result = self._bank_operation(
                    row["issuer_bank_code"], "/accounts/payment-reversals",
                    dict(reversal_op_key=key, settlement_ref=settlement_ref,
                         debit_id=row["debit_id"], amount=amount, currency=currency),
                    action="reversal", operation_key=key,
                    settlement_ref=settlement_ref, amount=amount, currency=currency,
                    debit_id=row["debit_id"])
                if result is None:
                    return self._signed_payment(self._load_payment(ref))
                if result["status"] == "declined":
                    self._advance(ref, (phase,), "manual_review",
                                  settlement_failure_code=result["reason_code"])
                else:
                    self._advance(ref, (phase,), "reversed", reversal_id=result["operation_id"])
        return self._signed_payment(self._load_payment(ref))

    def authorise_and_settle(self, payload: dict) -> dict:
        routing = self._validate_gateway_payload(payload)
        issuer_code = self._route(routing["card_number"])
        self._remember(routing, issuer_code)
        ref = routing["transaction_ref"]
        row = self._load_payment(ref)
        if row["phase"] == "authorisation_pending":
            bank_payload = dict(card_number=routing["card_number"],
                                account_number=routing["card_number"],
                                transaction_ref=ref,
                                idempotency_key=routing["idempotency_key"],
                                amount=routing["amount"], currency=routing["currency"])
            try:
                body = self._bank_call(issuer_code, "POST", "/authorise", bank_payload)
            except NetworkError as exc:
                if exc.code == "bank_unavailable":
                    return self._signed_payment(row)
                raise
            auth = self._verified_authorise_result(
                issuer_code, body, ref, routing["amount"], routing["currency"])
            if auth["decision"] == "declined":
                self._advance(ref, ("authorisation_pending",), "authorisation_declined",
                              authorisation_id=auth["authorisation_id"],
                              authorisation_decision="declined",
                              decline_reason=auth["decline_reason"])
            else:
                new_ref = f"SET-{str(getattr(uuid, 'uuid7', uuid.uuid4)()).upper()}"
                self._advance(ref, ("authorisation_pending",), "debit_pending",
                              authorisation_id=auth["authorisation_id"],
                              authorisation_decision="approved", settlement_ref=new_ref)
        return self._resume_payment(ref)

    def lookup(self, ref: str) -> dict:
        if not isinstance(ref, str) or not REF.fullmatch(ref):
            raise NetworkError("invalid_reference", "A valid transaction reference is required.", 400)
        return self._signed_payment(self._load_payment(ref))

    def resume(self, ref: str) -> dict:
        if not isinstance(ref, str) or not REF.fullmatch(ref):
            raise NetworkError("invalid_reference", "A valid transaction reference is required.", 400)
        return self._resume_payment(ref)


    # Verify an acquirer account before it is saved by the gateway.
    def verify_account(self, payload):
        """Route a settlement-account check to the bank selected by its code."""
        if not isinstance(payload, dict):
            raise NetworkError("invalid_request", "A JSON object is required.", 400)
        code = payload.get("bank_code")
        account_number = payload.get("account_number")
        holder_name = payload.get("account_holder_name")
        if not isinstance(code, str) or code not in self.banks:
            raise NetworkError("unsupported_bank", "Select a supported simulated bank.", 400)
        if not isinstance(account_number, str) or not re.fullmatch(
            r"[A-Za-z0-9-]{4,34}", account_number.strip()
        ):
            raise NetworkError("invalid_account", "A valid account number is required.", 400)
        if not isinstance(holder_name, str) or not 2 <= len(" ".join(holder_name.split())) <= 150:
            raise NetworkError("invalid_account", "A valid account holder name is required.", 400)

        bank_payload = {
            "account_number": account_number.strip().upper(),
            "account_holder_name": " ".join(holder_name.split()),
        }
        body = self._bank_call(code, "POST", "/accounts/verify", bank_payload)
        if type(body.get("verified")) is not bool:
            raise NetworkError("invalid_bank_response", "The bank returned an invalid verification result.", 502)
        if body.get("account_status") is not None and not isinstance(body["account_status"], str):
            raise NetworkError("invalid_bank_response", "The bank returned an invalid verification result.", 502)
        if body.get("currency") is not None and not re.fullmatch(r"[A-Z]{3}", str(body["currency"])):
            raise NetworkError("invalid_bank_response", "The bank returned an invalid verification result.", 502)

        result = {
            "bank_code": code,
            "verified": body["verified"],
            "account_status": body.get("account_status"),
            "currency": body.get("currency"),
            "message": "Account verified." if body["verified"] else "The account details could not be verified.",
        }
        result["signature"] = signature(result, self.secret)
        return result
