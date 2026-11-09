"""Provision a pinned GitHub release bundle for local gateway startup."""

import hashlib
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

import requests

from control.fraud_model_control import DEFAULT_MODEL_PATH, FraudModelError


GITHUB_ASSET_URL = re.compile(
    r"https://api\.github\.com/repos/[a-zA-Z0-9_-]+/[a-zA-Z0-9_.-]+/releases/assets/[0-9]+"
)
CHUNK_SIZE = 1024 * 1024


def _download_asset(url: str, token: str, expected_sha256: str, destination: Path) -> None:
    temporary_path = None
    try:
        with requests.get(
            url,
            headers={"Accept": "application/octet-stream", "Authorization": f"Bearer {token}"},
            stream=True,
            timeout=(10, 60),
        ) as response:
            response.raise_for_status()
            digest = hashlib.sha256()
            with NamedTemporaryFile(dir=destination.parent, suffix=".part", delete=False) as output:
                temporary_path = Path(output.name)
                for chunk in response.iter_content(chunk_size=CHUNK_SIZE):
                    output.write(chunk)
                    digest.update(chunk)

        if digest.hexdigest() != expected_sha256:
            raise FraudModelError("The downloaded fraud model does not match FRAUD_MODEL_SHA256.")
        temporary_path.replace(destination)
    except requests.HTTPError as exc:
        raise FraudModelError(f"GitHub rejected the fraud model download (HTTP {exc.response.status_code}).") from None
    except requests.RequestException:
        raise FraudModelError("Could not download the fraud model from GitHub.") from None
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def prepare_local_fraud_model() -> Path | None:
    """Return a verified release bundle, or None when remote provisioning is off."""
    url = os.getenv("FRAUD_MODEL_ASSET_URL", "").strip()
    if not url:
        return None
    if not GITHUB_ASSET_URL.fullmatch(url):
        raise FraudModelError("FRAUD_MODEL_ASSET_URL must be a GitHub release asset API URL.")

    expected_sha256 = os.getenv("FRAUD_MODEL_SHA256", "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
        raise FraudModelError("FRAUD_MODEL_SHA256 must be a 64-character SHA-256 checksum.")

    destination = DEFAULT_MODEL_PATH.with_name(f"fraud_model.{expected_sha256}.joblib")
    if destination.is_file():
        with destination.open("rb") as bundle:
            if hashlib.file_digest(bundle, "sha256").hexdigest() == expected_sha256:
                return destination

    token = os.getenv("GITHUB_MODEL_TOKEN", "").strip()
    if not token:
        raise FraudModelError("GITHUB_MODEL_TOKEN is required to download the configured fraud model.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    _download_asset(url, token, expected_sha256, destination)
    return destination
