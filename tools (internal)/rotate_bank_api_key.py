"""Rotate a simulated-bank API key without resetting bank accounts or history.

Run from the FYP repository root:
    ./.venv/Scripts/python.exe ./tools/rotate_bank_api_key.py --bank a --bank-code BANKA

The generated plaintext key is printed once. Copy it immediately into
veloragate/.env as BANK_API_KEY, then restart VeloraGate.
"""

import argparse
import sys
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    # argparse.ArgumentParser   --> Used to get arguments from the command line
    parser = argparse.ArgumentParser(
        description="Rotate one simulated bank's API key without resetting its data."
    )

    parser.add_argument(
        "--bank",
        required=True,
        choices=("a", "b", "c"),
        help="Simulated bank application whose credential should be rotated.",
    )

    # Add an argument for the bank code
    parser.add_argument(
        "--bank-code",
        required=True,
        help="Active simulated-bank code to rotate, for example BANKA.",
    )
    args = parser.parse_args()

    bank_directory = REPOSITORY_ROOT / f"simulated_bank_{args.bank}"
    if not bank_directory.is_dir():
        print(f"Bank application folder not found: {bank_directory}", file=sys.stderr)
        return 1

    sys.path.insert(0, str(bank_directory))
    from app import app
    from control.bank_control import rotate_bank_api_key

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
    print("Update veloragate/.env, then restart VeloraGate.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
