"""Rotate a simulated-bank API key without resetting bank accounts or history.

Run from the simulated_bank folder:
    ../venv/Scripts/python.exe ./rotate_bank_api_key.py --bank-code SIMDBS

The generated plaintext key is printed once. Copy it immediately into the
gateway root .env as BANK_API_KEY, then restart VeloraGate.
"""

import argparse
import sys

from app import app
from control.bank_control import rotate_bank_api_key


def main() -> int:
    # argparse.ArgumentParser   --> Used to get arguments from the command line
    parser = argparse.ArgumentParser(
        description="Rotate one simulated bank's API key without resetting its data."
    )

    # Add an argument for the bank code
    parser.add_argument(
        "--bank-code",
        required=True,
        help="Active simulated-bank code to rotate, for example SIMDBS.",
    )
    args = parser.parse_args()

    with app.app_context():
        result = rotate_bank_api_key(args.bank_code)

    if not result.success or result.bank_code is None or result.api_key is None:
        print(f"Rotation failed: {result.message}", file=sys.stderr)
        # Debug
        print(result)

        return 1

    print("Bank API key rotated successfully.")
    print("Copy this value now. It cannot be recovered from the database later:")
    print(f"BANK_CODE={result.bank_code}")
    print(f"BANK_API_KEY={result.api_key}")
    print("Update the gateway root .env, then restart VeloraGate.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
