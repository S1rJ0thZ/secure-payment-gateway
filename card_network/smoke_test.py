"""Verify configured live demo databases using temporary HTTP service ports.

Creates one authorisation per bank, verifies retry/status and unchanged balances,
then stops only the processes it started. Does not create gateway transactions.
Run explicitly: python card_network/smoke_test.py
"""

import importlib.util
import os
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import ExitStack, closing
from decimal import Decimal
from pathlib import Path

import requests
from dotenv import dotenv_values
from sqlalchemy import text


ROOT = Path(__file__).resolve().parents[1]


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def stop(process):
    if process.poll() is None:
        process.terminate()
    process.wait(timeout=10)


def launch(stack, path, env, log_path, health_path, port_var):
    with closing(socket.socket()) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    log = stack.enter_context(open(log_path, "w"))
    process = subprocess.Popen([sys.executable, str(path)], cwd=ROOT,
                               env={**env, port_var: str(port), "FLASK_DEBUG": "false"}, stdout=log, stderr=log)
    stack.callback(stop, process)
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 15
    while True:
        try:
            if requests.get(base + health_path, timeout=1).status_code == 200:
                return base
        except requests.RequestException:
            pass
        if process.poll() is not None or time.monotonic() > deadline:
            raise RuntimeError(f"{path.parent.name} failed to start.")
        time.sleep(.1)


def main():
    setup = load_module("network_setup", ROOT / "tools (internal)/setup_card_network.py")
    gateway = load_module("network_smoke_client", ROOT / "veloragate/control/bank_client.py")
    gateway_env = dotenv_values(ROOT / "veloragate/.env")
    for key in ["CARD_NETWORK_API_KEY", "CARD_NETWORK_SIGNING_KEY"]:
        os.environ[key] = gateway_env[key]
    with ExitStack() as stack:
        logs = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        network_env = dict(os.environ)
        engines = {}
        balances = {}
        for letter in "ABC":
            engine = setup.bank_engine(letter)
            stack.callback(engine.dispose)
            engines[letter] = engine
            with engine.connect() as conn:
                balances[letter] = conn.execute(text("SELECT account_id, balance FROM simulated_bank_accounts ORDER BY account_id")).all()
            base = launch(stack, ROOT / f"simulated_bank_{letter.lower()}/app.py", dict(os.environ),
                          logs / f"bank-{letter}.log", "/api/bank/health", "BANK_PORT")
            network_env[f"BANK_{letter}_API_URL"] = base + "/api/bank"
        base = launch(stack, ROOT / "card_network/app.py", network_env, logs / "network.log",
                      "/api/network/health", "CARD_NETWORK_PORT")
        os.environ["CARD_NETWORK_API_URL"] = base + "/api/network"
        for letter, (pan, _) in setup.DEMO_CARDS.items():
            ref = "SMOKE-" + uuid.uuid4().hex
            args = dict(account_number=pan, transaction_ref=ref, idempotency_key=ref, amount=Decimal("1.00"))
            result = gateway.request_authorisation(**args)
            if not result.success or result.decision != "approved" or result.bank_code != "BANK" + letter:
                raise RuntimeError(f"Bank {letter}: {result.message}")
            retry = gateway.request_authorisation(**args)
            status = gateway.check_authorisation(ref)
            if not retry.success or not status.success or retry.authorisation_id != result.authorisation_id or status.authorisation_id != result.authorisation_id:
                raise RuntimeError(f"Bank {letter}: retry or status check failed.")
            with engines[letter].connect() as conn:
                current = conn.execute(text("SELECT account_id, balance FROM simulated_bank_accounts ORDER BY account_id")).all()
            if current != balances[letter]:
                raise RuntimeError(f"Bank {letter}: a balance changed during the smoke test.")
            print(f"Bank {letter}: gateway -> network -> bank approved; retry and status verified; balances unchanged.")
    print("Live smoke test passed. Temporary service processes stopped.")


if __name__ == "__main__":
    main()
