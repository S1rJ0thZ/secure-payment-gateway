"""Approved payment-service inventory shown in the administrator portal."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ApprovedBankView:
    name: str
    code: str
    bank_type: str
    payment_method: str
    approval_status: str


# These are platform-vetted integrations, not administrator-created records.
APPROVED_BANKS = (
    ApprovedBankView("Simulated Bank A", "BANKA", "Simulated bank", "Card payments", "approved"),
    ApprovedBankView("Simulated Bank B", "BANKB", "Simulated bank", "Card payments", "approved"),
    ApprovedBankView("Simulated Bank C", "BANKC", "Simulated bank", "Card payments", "approved"),
)
