r"""Start and supervise every local VeloraGate HTTPS service.

Run from any directory with the repository virtual environment:

    .\.venv\Scripts\python.exe .\start_all_services.py

Press Ctrl+C once to stop all services cleanly.
"""

from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

from dotenv import dotenv_values


ROOT = Path(__file__).resolve().parent
GATEWAY_STARTUP_TIMEOUT = 15 * 60
SERVICES = (
    ("Bank A", "bank-a.test", 5001, ROOT / "simulated_bank_a" / "app.py", "bank-a"),
    ("Bank B", "bank-b.test", 5002, ROOT / "simulated_bank_b" / "app.py", "bank-b"),
    ("Bank C", "bank-c.test", 5003, ROOT / "simulated_bank_c" / "app.py", "bank-c"),
    ("Card Network", "card-network.test", 5004, ROOT / "card_network" / "app.py", "card-network"),
    ("VeloraGate", "veloragate.test", 5000, ROOT / "veloragate" / "app.py", "veloragate"),
    ("Merchant", "merchant.test", 8000, ROOT / "external_merchant" / "app.py", "merchant"),
)


def _check_setup() -> list[str]:
    problems: list[str] = []
    ca_file = ROOT / "certificates" / "local" / "ca" / "fyp-root-ca.crt"
    if not ca_file.is_file():
        problems.append(f"Missing Root CA certificate: {ca_file}")

    for name, hostname, port, app_file, certificate_name in SERVICES:
        if not app_file.is_file():
            problems.append(f"Missing {name} entry point: {app_file}")
        certificate_directory = ROOT / "certificates" / "local" / certificate_name
        for suffix in ("crt", "key"):
            path = certificate_directory / f"{certificate_name}.{suffix}"
            if not path.is_file():
                problems.append(f"Missing {name} TLS file: {path}")
        try:
            addresses = {item[4][0] for item in socket.getaddrinfo(hostname, port)}
        except socket.gaierror:
            addresses = set()
        if "127.0.0.1" not in addresses:
            problems.append(
                f"{hostname} does not resolve to 127.0.0.1; check the Windows hosts file."
            )

    return problems


def _occupied_ports(services) -> list[int]:
    occupied: list[int] = []
    for _, _, port, _, _ in services:
        with socket.socket() as listener:
            try:
                listener.bind(("127.0.0.1", port))
            except OSError:
                occupied.append(port)
    return occupied


def _wait_for_gateway(process: subprocess.Popen, port: int) -> None:
    deadline = time.monotonic() + GATEWAY_STARTUP_TIMEOUT
    print("Waiting for VeloraGate to listen. The first model download can take a few minutes.", flush=True)
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"VeloraGate exited during startup with code {process.returncode}.")
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return
        except OSError:
            time.sleep(0.5)
    raise RuntimeError(f"VeloraGate did not listen on port {port} within 15 minutes. Check its startup output.")


def _stop_all(processes: list[tuple[str, subprocess.Popen]]) -> None:
    for _, process in reversed(processes):
        if process.poll() is None:
            process.terminate()
    for name, process in reversed(processes):
        if process.poll() is not None:
            continue
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            print(f"{name} did not stop in time; forcing it to exit.")
            process.kill()
    for _, process in processes:
        process.wait()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="validate certificates, hostnames and ports without starting services",
    )
    args = parser.parse_args()

    gateway_env = dotenv_values(ROOT / "veloragate" / ".env")
    try:
        gateway_port = int(os.getenv("VELORAGATE_PORT", gateway_env.get("VELORAGATE_PORT") or "5000"))
    except ValueError:
        print("VELORAGATE_PORT must be an integer.", file=sys.stderr)
        return 1
    if not 1 <= gateway_port <= 65535:
        print("VELORAGATE_PORT must be between 1 and 65535.", file=sys.stderr)
        return 1
    services = tuple(
        (name, host, gateway_port if name == "VeloraGate" else port, app_file, certificate_name)
        for name, host, port, app_file, certificate_name in SERVICES
    )
    problems = _check_setup()
    occupied = _occupied_ports(services)
    problems.extend(f"Port {port} is already in use." for port in occupied)
    if problems:
        print("Cannot start the local services:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    if args.check:
        print("Local TLS files, hostnames and service ports are ready.")
        return 0

    environment = os.environ.copy()
    # Disable the Flask reloader so each service has exactly one supervised process.
    environment["FLASK_DEBUG"] = "false"
    processes: list[tuple[str, subprocess.Popen]] = []
    try:
        for name, hostname, port, app_file, _ in services:
            print(f"Starting {name}: https://{hostname}:{port}")
            process = subprocess.Popen(
                [sys.executable, str(app_file)],
                cwd=ROOT,
                env=environment,
            )
            processes.append((name, process))
            if name == "VeloraGate":
                _wait_for_gateway(process, port)
                continue
            time.sleep(0.5)
            if process.poll() is not None:
                raise RuntimeError(f"{name} exited during startup with code {process.returncode}.")

        print("\nAll services are running.")
        print("Merchant:   https://merchant.test:8000")
        print(f"VeloraGate: https://veloragate.test:{gateway_port}")
        print("Press Ctrl+C to stop everything.\n")

        while True:
            for name, process in processes:
                return_code = process.poll()
                if return_code is not None:
                    raise RuntimeError(f"{name} stopped unexpectedly with code {return_code}.")
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nStopping all services...")
        return 0
    except RuntimeError as exc:
        print(f"\n{exc}", file=sys.stderr)
        return 1
    finally:
        _stop_all(processes)


if __name__ == "__main__":
    raise SystemExit(main())
