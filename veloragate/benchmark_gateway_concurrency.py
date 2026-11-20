r"""Exercise the real VeloraGate payment flow with concurrent HTTP clients.

The benchmark creates merchant payment intents, confirms them through the
authenticated hosted-checkout endpoint with vaulted cards, runs the persisted
fraud assessment, and waits for card-network settlement. It is a live additive
demo and creates BENCH-* records in the gateway, network and bank databases.

Start all services, then run from the repository root::

    .\.venv\Scripts\python.exe .\veloragate\benchmark_gateway_concurrency.py
"""

from __future__ import annotations

import argparse
import os
import statistics
import sys
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlparse

import requests
from dotenv import dotenv_values
from sqlalchemy import func, select


ROOT = Path(__file__).resolve().parents[1]
VELORAGATE_DIR = ROOT / "veloragate"
if str(VELORAGATE_DIR) not in sys.path:
    sys.path.insert(0, str(VELORAGATE_DIR))

from app import app as gateway_app  # noqa: E402
from control.fraud_model_control import score_payment  # noqa: E402
from control.payment_control import vault_card  # noqa: E402
from database import db  # noqa: E402
from entity.customer import Customer  # noqa: E402
from entity.customer_card_vault import CustomerCardVault  # noqa: E402
from entity.fraud_assessment import FraudAssessment  # noqa: E402
from entity.merchant import Merchant  # noqa: E402
from entity.merchant_api_key import MerchantAPIKey  # noqa: E402
from entity.transaction import Transaction  # noqa: E402
from entity.user import User  # noqa: E402


DEMO_CARDS = (
    ("BANKA", "4242424242424242"),
    ("BANKB", "5555555555554444"),
    ("BANKC", "4000000000000002"),
)


@dataclass(frozen=True)
class DemoContext:
    intent_url: str
    base_url: str
    client_id: str
    client_secret: str
    cookie_name: str
    cookie_value: str
    csrf_token: str
    token_ids: tuple[str, ...]
    verify: bool | str
    merchant_category: str
    customer_age: int
    customer_id: int


@dataclass(frozen=True)
class PaymentAttempt:
    reference: str
    elapsed_seconds: float
    successful: bool
    status: str
    settlement_status: str
    message: str


@dataclass(frozen=True)
class PaymentTrace:
    fraud_decision: str
    bank_code: str


_PRINT_LOCK = threading.Lock()


def print_progress(batch: str, index: int, total: int, stage: str, message: str) -> None:
    """Write one complete progress line without interleaving worker output."""
    width = len(str(total))
    timestamp = datetime.now().strftime("%H:%M:%S")
    with _PRINT_LOCK:
        print(
            f"[{timestamp}] [{batch} {index + 1:0{width}d}/{total}] "
            f"{stage.upper():<13} {message}",
            flush=True,
        )


def tls_verify_for(url: str) -> bool | str:
    if urlparse(url).scheme.lower() != "https":
        return True
    ca_file = Path(
        os.getenv(
            "TLS_CA_CERT_FILE",
            ROOT / "certificates" / "local" / "ca" / "fyp-root-ca.crt",
        )
    )
    if not ca_file.is_file():
        raise RuntimeError(f"The TLS Root CA certificate was not found: {ca_file}")
    return str(ca_file)


def _configured_merchant() -> tuple[str, str, str]:
    values = dotenv_values(ROOT / "external_merchant" / ".env")
    intent_url = os.getenv("PAYMENT_GATEWAY_URL") or values.get("PAYMENT_GATEWAY_URL")
    client_id = os.getenv("VELORAGATE_CLIENT_ID") or values.get("VELORAGATE_CLIENT_ID")
    client_secret = os.getenv("VELORAGATE_CLIENT_SECRET") or values.get("VELORAGATE_CLIENT_SECRET")
    if not all((intent_url, client_id, client_secret)):
        raise RuntimeError(
            "Configure PAYMENT_GATEWAY_URL, VELORAGATE_CLIENT_ID and "
            "VELORAGATE_CLIENT_SECRET in external_merchant/.env."
        )
    return str(intent_url), str(client_id), str(client_secret)


def prepare_demo_context(customer_email: str | None) -> DemoContext:
    intent_url, client_id, client_secret = _configured_merchant()
    base_url = intent_url.rsplit("/api/v1/payment-intents", 1)[0]

    with gateway_app.app_context():
        api_key = db.session.scalar(
            select(MerchantAPIKey).where(
                MerchantAPIKey.client_id == client_id,
                MerchantAPIKey.status == "active",
            )
        )
        merchant = db.session.get(Merchant, api_key.merchant_id) if api_key else None
        if merchant is None:
            raise RuntimeError("The configured external-merchant credential is not active.")

        if customer_email:
            user = db.session.scalar(
                select(User).where(
                    User.email == customer_email.strip().lower(),
                    User.role == "customer",
                    User.account_status == "active",
                )
            )
        else:
            user = db.session.scalar(
                select(User)
                .join(CustomerCardVault, CustomerCardVault.customer_id == User.user_id)
                .where(
                    User.role == "customer",
                    User.account_status == "active",
                    CustomerCardVault.status == "active",
                )
                .order_by(User.user_id)
                .limit(1)
            )
        if user is None:
            raise RuntimeError(
                "No active customer with a saved card was found. Supply --customer-email."
            )
        customer = db.session.get(Customer, user.user_id)
        if customer is None:
            raise RuntimeError("The selected customer profile is missing.")

        # The user explicitly authorised adding demo cards. vault_card is
        # idempotent per customer/PAN and stores encrypted PANs, never CVCs.
        cards = [
            vault_card(
                customer_id=user.user_id,
                pan=pan,
                exp_month=12,
                exp_year=2035,
            )
            for _, pan in DEMO_CARDS
        ]
        db.session.commit()

        csrf_token = uuid.uuid4().hex
        authenticated_at = time.time()
        serializer = gateway_app.session_interface.get_signing_serializer(gateway_app)
        if serializer is None:
            raise RuntimeError("VeloraGate's session signer is unavailable.")
        cookie_value = serializer.dumps(
            {
                "user_id": user.user_id,
                "email": user.email,
                "role": "customer",
                "_authenticated_at": authenticated_at,
                "_last_activity_at": authenticated_at,
                "_csrf_token": csrf_token,
                "_permanent": False,
            }
        )
        age = customer.age_on(datetime.now(UTC).date())
        customer_id = user.user_id
        token_ids = tuple(card.token_id for card in cards)
        merchant_category = merchant.business_type

    return DemoContext(
        intent_url=intent_url,
        base_url=base_url,
        client_id=client_id,
        client_secret=client_secret,
        cookie_name=gateway_app.config["SESSION_COOKIE_NAME"],
        cookie_value=cookie_value,
        csrf_token=csrf_token,
        token_ids=token_ids,
        verify=tls_verify_for(intent_url),
        merchant_category=merchant_category,
        customer_age=age,
        customer_id=customer_id,
    )


def precheck_fraud(context: DemoContext, amount: Decimal) -> None:
    decisions = Counter()
    now = datetime.now()
    for gap in (-1.0, 0.0, 0.01, 1.0):
        result = score_payment(
            timestamp=now,
            category=context.merchant_category,
            amount=amount,
            customer_age=context.customer_age,
            seconds_since_previous_transaction=gap,
        )
        decisions[result.decision] += 1
    if set(decisions) != {"allow"}:
        raise RuntimeError(
            "The selected live customer/merchant profile is not consistently low risk: "
            + ", ".join(f"{key}={value}" for key, value in sorted(decisions.items()))
        )
    print("Fraud-model precheck: representative velocity values all allow")


def payment_trace(reference: str, expected_bank: str) -> PaymentTrace:
    """Read the decisions persisted by the completed gateway request."""
    with gateway_app.app_context():
        transaction = db.session.get(Transaction, reference)
        assessment = db.session.scalar(
            select(FraudAssessment)
            .where(FraudAssessment.transaction_ref == reference)
            .order_by(FraudAssessment.assessment_id.desc())
            .limit(1)
        )
        bank_reference = transaction.bank_authorisation_ref if transaction else None
        bank_code = (
            bank_reference.split(":", 1)[0]
            if bank_reference and ":" in bank_reference
            else expected_bank
        )
        trace = PaymentTrace(
            fraud_decision=assessment.decision if assessment else "not recorded",
            bank_code=bank_code,
        )
        db.session.remove()
        return trace


def execute_payment(
    index: int,
    total: int,
    batch: str,
    run_id: str,
    amount: Decimal,
    context: DemoContext,
) -> PaymentAttempt:
    order_reference = f"BENCH-{run_id}-{index:04d}"
    expected_bank = DEMO_CARDS[index % len(DEMO_CARDS)][0]
    merchant_headers = {
        "X-Client-ID": context.client_id,
        "X-Client-Secret": context.client_secret,
        "Idempotency-Key": f"IDEM-{order_reference}",
    }
    started = time.perf_counter()
    reference = order_reference
    print_progress(batch, index, total, "intent", f"creating {order_reference}")
    try:
        intent_response = requests.post(
            context.intent_url,
            json={
                "order_reference": order_reference,
                "amount": format(amount, ".2f"),
                "currency": "SGD",
            },
            headers=merchant_headers,
            timeout=(3.05, 20),
            verify=context.verify,
        )
        intent_body = intent_response.json()
        if intent_response.status_code not in {200, 201}:
            raise RuntimeError(str(intent_body.get("message", "intent creation failed")))
        reference = str(intent_body["transaction_ref"])
        print_progress(batch, index, total, "intent", f"created {reference}")
        print_progress(batch, index, total, "fraud", "evaluating saved-card payment")
        print_progress(
            batch,
            index,
            total,
            "processing",
            f"fraud -> {expected_bank} authorisation -> settlement",
        )

        confirm_response = requests.post(
            f"{context.base_url}/api/v1/payment-intents/{reference}/confirm",
            data={
                "_csrf_token": context.csrf_token,
                "vault_token_id": context.token_ids[index % len(context.token_ids)],
            },
            cookies={context.cookie_name: context.cookie_value},
            timeout=(3.05, 30),
            allow_redirects=False,
            verify=context.verify,
        )
        print_progress(
            batch,
            index,
            total,
            "gateway",
            f"confirmation returned HTTP {confirm_response.status_code}",
        )
        status_response = requests.get(
            f"{context.base_url}/api/v1/transactions/{reference}",
            headers={
                "X-Client-ID": context.client_id,
                "X-Client-Secret": context.client_secret,
            },
            timeout=(3.05, 20),
            verify=context.verify,
        )
        body = status_response.json()
        status = str(body.get("status", "error"))
        settlement_status = str(body.get("settlement_status", "error"))
        trace = payment_trace(reference, expected_bank)
        print_progress(batch, index, total, "fraud", f"decision={trace.fraud_decision}")
        print_progress(
            batch,
            index,
            total,
            "authorisation",
            f"status={status} bank={trace.bank_code}",
        )
        print_progress(
            batch,
            index,
            total,
            "settlement",
            f"status={settlement_status}",
        )
        successful = (
            status_response.status_code == 200
            and status == "approved"
            and settlement_status == "settled"
        )
        message = str(body.get("message") or body.get("failure_code") or status)
    except (KeyError, ValueError, RuntimeError, requests.RequestException) as exc:
        status = "error"
        settlement_status = "error"
        successful = False
        message = str(exc)
        print_progress(batch, index, total, "error", message)
    elapsed = time.perf_counter() - started
    print_progress(
        batch,
        index,
        total,
        "complete",
        f"{status}/{settlement_status} in {elapsed:.3f} s",
    )
    return PaymentAttempt(
        reference=reference,
        elapsed_seconds=elapsed,
        successful=successful,
        status=status,
        settlement_status=settlement_status,
        message=message,
    )


def run_batch(
    *,
    count: int,
    workers: int,
    amount: Decimal,
    context: DemoContext,
    batch: str,
) -> tuple[float, list[PaymentAttempt]]:
    run_id = uuid.uuid4().hex[:10]
    release = threading.Event()

    def waiting_payment(index: int) -> PaymentAttempt:
        release.wait()
        return execute_payment(index, count, batch, run_id, amount, context)

    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="gateway-payment") as pool:
        futures = [pool.submit(waiting_payment, index) for index in range(count)]
        started = time.perf_counter()
        release.set()
        results = [future.result() for future in as_completed(futures)]
    return time.perf_counter() - started, results


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    index = min(len(ordered) - 1, round((len(ordered) - 1) * fraction))
    return ordered[index]


def assessment_counts(references: list[str]) -> Counter:
    with gateway_app.app_context():
        return Counter(
            db.session.scalars(
                select(FraudAssessment.decision).where(
                    FraudAssessment.transaction_ref.in_(references)
                )
            )
        )


def persisted_transaction_count(references: list[str]) -> int:
    """Confirm that this run created its expected VeloraGate transaction rows."""
    if not references:
        return 0
    with gateway_app.app_context():
        count = db.session.scalar(
            select(func.count(Transaction.transaction_ref)).where(
                Transaction.transaction_ref.in_(references)
            )
        )
        db.session.remove()
        return int(count or 0)


def print_summary(label: str, elapsed: float, results: list[PaymentAttempt]) -> None:
    durations = [result.elapsed_seconds for result in results]
    successes = sum(result.successful for result in results)
    outcomes = Counter(
        f"{result.status}/{result.settlement_status}" for result in results
    )
    assessments = assessment_counts([result.reference for result in results])
    print(f"\n{label}")
    print(f"  Completed:  {successes}/{len(results)} approved and settled")
    print(f"  Wall time:  {elapsed:.3f} s")
    print(f"  Throughput: {len(results) / elapsed:.2f} payments/s")
    print(
        f"  Latency:    p50={statistics.median(durations):.3f} s, "
        f"p95={percentile(durations, 0.95):.3f} s, max={max(durations):.3f} s"
    )
    print("  Fraud:      " + ", ".join(f"{k}={v}" for k, v in sorted(assessments.items())))
    print("  Outcomes:   " + ", ".join(f"{k}={v}" for k, v in sorted(outcomes.items())))
    for result in [item for item in results if not item.successful][:5]:
        print(f"  Failure:    {result.reference} ({result.message})")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--workers", type=int, default=10)
    parser.add_argument("--amount", type=Decimal, default=Decimal("0.01"))
    parser.add_argument("--customer-email")
    args = parser.parse_args()
    if not 1 <= args.count <= 1000:
        parser.error("--count must be between 1 and 1000")
    if not 1 <= args.workers <= args.count:
        parser.error("--workers must be between 1 and --count")
    if not args.amount.is_finite() or not Decimal("0.01") <= args.amount <= Decimal("10.00"):
        parser.error("--amount must be between 0.01 and 10.00")
    if args.amount != args.amount.quantize(Decimal("0.01")):
        parser.error("--amount must have at most two decimal places")
    return args


def main() -> int:
    args = parse_args()
    context = prepare_demo_context(args.customer_email)
    print(f"Gateway endpoint: {context.intent_url}")
    precheck_fraud(context, args.amount)
    print(
        "Gateway demo cards ready: "
        + ", ".join(f"{bank} ending {pan[-4:]}" for bank, pan in DEMO_CARDS)
    )

    single_elapsed, single_results = run_batch(
        count=1, workers=1, amount=args.amount, context=context, batch="baseline"
    )
    print_summary("Single end-to-end gateway payment", single_elapsed, single_results)

    concurrent_elapsed, concurrent_results = run_batch(
        count=args.count,
        workers=args.workers,
        amount=args.amount,
        context=context,
        batch="concurrent",
    )
    print_summary(
        f"{args.count} end-to-end gateway payments ({args.workers} workers)",
        concurrent_elapsed,
        concurrent_results,
    )

    estimated_sequential = single_elapsed * args.count
    print(f"\nEstimated sequential time: {estimated_sequential:.3f} s")
    print(f"Estimated concurrency speed-up: {estimated_sequential / concurrent_elapsed:.2f}x")
    all_results = single_results + concurrent_results
    persisted = persisted_transaction_count([result.reference for result in all_results])
    expected = len(all_results)
    print(f"Gateway transaction rows created: {persisted}/{expected}")
    if persisted != expected:
        print(
            "ERROR: the benchmark did not persist every payment in VeloraGate. "
            "Review the failures above and confirm that PAYMENT_GATEWAY_URL points "
            "to the same VeloraGate instance used by the admin portal.",
            file=sys.stderr,
        )
        return 1
    return 0 if all(result.successful for result in all_results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
