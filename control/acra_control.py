"""Verify Singapore business details against ACRA's open dataset."""

import json
import os
import unicodedata
from dataclasses import dataclass

import requests
from requests import RequestException


ACRA_DATASET_URL = "https://data.gov.sg/api/action/datastore_search"
ACRA_DATASET_ID = os.getenv(
    "ACRA_DATASET_ID", "d_3f960c10fed6145404ca7b821f263b87"
)


@dataclass(frozen=True)
class AcraVerificationResult:
    verified: bool
    message: str
    entity_name: str | None = None
    entity_status: str | None = None
    entity_type: str | None = None


def _normalise_business_name(value: str) -> str:
    """Make harmless case, punctuation and spacing differences comparable."""
    normalised = unicodedata.normalize("NFKC", value).casefold()
    without_punctuation = "".join(
        character if character.isalnum() else " " for character in normalised
    )
    return " ".join(without_punctuation.split())


def _find_entity_by_uen(uen: str) -> dict | None:
    response = requests.get(
        ACRA_DATASET_URL,
        params={
            "resource_id": ACRA_DATASET_ID,
            "limit": 1,
            "fields": "uen,uen_status_desc,entity_name,entity_type_desc",
            "filters": json.dumps({"uen": uen}),
        },
        timeout=8,
    )
    response.raise_for_status()

    payload = response.json()
    if payload.get("success") is not True:
        raise ValueError("Data.gov.sg returned an unsuccessful response")

    records = payload.get("result", {}).get("records", [])
    if not isinstance(records, list):
        raise ValueError("Data.gov.sg returned an unexpected response")
    return records[0] if records else None


def verify_acra_business(*, uen: str, business_name: str) -> AcraVerificationResult:
    """Confirm that a UEN is registered and belongs to the supplied business name."""
    cleaned_uen = uen.strip().upper()

    try:
        entity = _find_entity_by_uen(cleaned_uen)
    except (RequestException, TypeError, ValueError):
        return AcraVerificationResult(
            False,
            "ACRA verification is temporarily unavailable. Please try again.",
        )

    if entity is None:
        return AcraVerificationResult(
            False,
            "The UEN could not be found in ACRA records.",
        )

    entity_name = str(entity.get("entity_name") or "").strip()
    entity_status = str(entity.get("uen_status_desc") or "").strip()
    entity_type = str(entity.get("entity_type_desc") or "").strip()

    if entity_status.casefold() != "registered":
        return AcraVerificationResult(
            False,
            "The business is not currently registered with ACRA.",
            entity_name=entity_name or None,
            entity_status=entity_status or None,
            entity_type=entity_type or None,
        )

    if not entity_name or _normalise_business_name(entity_name) != _normalise_business_name(
        business_name
    ):
        return AcraVerificationResult(
            False,
            "The business name does not match the name registered for this UEN.",
            entity_name=entity_name or None,
            entity_status=entity_status,
            entity_type=entity_type or None,
        )

    return AcraVerificationResult(
        True,
        "Business details verified against ACRA records.",
        entity_name=entity_name,
        entity_status=entity_status,
        entity_type=entity_type or None,
    )
