"""Create the local FYP certificate authority and per-service TLS certificates.

This utility is for local development and demonstrations only. It creates one
private root CA and uses it to sign a separate certificate and private key for
each service. Generated material is written below ``certificates/local`` and is
excluded from Git.

Run from anywhere with:

    python "tools (internal)/generate_local_tls.py"

The command refuses to overwrite an existing local PKI. Delete or securely
archive the existing ``certificates/local`` directory before intentionally
creating a new CA, because clients that trust the previous CA will not trust a
replacement automatically.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

try:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
except ImportError as exc:  # pragma: no cover - convenience for fresh setups
    raise SystemExit(
        "The cryptography package is required. Install it with: "
        "python -m pip install cryptography"
    ) from exc


PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_ROOT = PROJECT_ROOT / "certificates" / "local"

CA_NAME = "VeloraGate FYP Local Root CA"
SERVICES = {
    "veloragate": "veloragate.test",
    "merchant": "merchant.test",
    "card-network": "card-network.test",
    "bank-a": "bank-a.test",
    "bank-b": "bank-b.test",
    "bank-c": "bank-c.test",
}


def _private_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=3072)


def _write_private_key(path: Path, key) -> None:
    path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )


def _write_certificate(path: Path, certificate: x509.Certificate) -> None:
    path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))


def _name(common_name: str) -> x509.Name:
    return x509.Name(
        [
            x509.NameAttribute(NameOID.COUNTRY_NAME, "SG"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "VeloraGate FYP"),
            x509.NameAttribute(NameOID.COMMON_NAME, common_name),
        ]
    )


def _create_root_ca(now: datetime):
    key = _private_key()
    subject = _name(CA_NAME)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA256())
    )
    return key, certificate


def _create_service_certificate(
    *, hostname: str, ca_key, ca_certificate: x509.Certificate, now: datetime
):
    key = _private_key()
    certificate = (
        x509.CertificateBuilder()
        .subject_name(_name(hostname))
        .issuer_name(ca_certificate.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=365))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=True,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName(hostname)]),
            critical=False,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )
    return key, certificate


def _validate_service_certificate(
    *, hostname: str, key, certificate: x509.Certificate, ca_certificate: x509.Certificate
) -> None:
    """Fail generation if a leaf key, signature, issuer, or hostname is wrong."""
    if certificate.issuer != ca_certificate.subject:
        raise RuntimeError(f"Unexpected certificate issuer for {hostname}.")
    if certificate.public_key().public_numbers() != key.public_key().public_numbers():
        raise RuntimeError(f"Certificate and private key do not match for {hostname}.")
    names = certificate.extensions.get_extension_for_class(
        x509.SubjectAlternativeName
    ).value.get_values_for_type(x509.DNSName)
    if names != [hostname]:
        raise RuntimeError(f"Unexpected certificate hostname for {hostname}: {names}")
    ca_certificate.public_key().verify(
        certificate.signature,
        certificate.tbs_certificate_bytes,
        padding.PKCS1v15(),
        certificate.signature_hash_algorithm,
    )


def _ensure_clean_destination() -> None:
    expected = [
        OUTPUT_ROOT / "ca" / "fyp-root-ca.crt",
        OUTPUT_ROOT / "ca" / "fyp-root-ca.key",
        *[
            OUTPUT_ROOT / service / f"{service}.{suffix}"
            for service in SERVICES
            for suffix in ("crt", "key")
        ],
    ]
    existing = [path for path in expected if path.exists()]
    if existing:
        joined = "\n  ".join(str(path) for path in existing)
        raise SystemExit(
            "Refusing to overwrite the existing local PKI:\n  "
            + joined
            + "\nKeep the existing CA or remove certificates/local intentionally before regenerating."
        )


def main() -> int:
    _ensure_clean_destination()
    now = datetime.now(UTC)
    ca_key, ca_certificate = _create_root_ca(now)

    ca_directory = OUTPUT_ROOT / "ca"
    ca_directory.mkdir(parents=True, exist_ok=True)
    _write_private_key(ca_directory / "fyp-root-ca.key", ca_key)
    _write_certificate(ca_directory / "fyp-root-ca.crt", ca_certificate)

    for service, hostname in SERVICES.items():
        directory = OUTPUT_ROOT / service
        directory.mkdir(parents=True, exist_ok=True)
        key, certificate = _create_service_certificate(
            hostname=hostname,
            ca_key=ca_key,
            ca_certificate=ca_certificate,
            now=now,
        )
        _validate_service_certificate(
            hostname=hostname,
            key=key,
            certificate=certificate,
            ca_certificate=ca_certificate,
        )
        _write_private_key(directory / f"{service}.key", key)
        _write_certificate(directory / f"{service}.crt", certificate)

    print(f"Created local Root CA and {len(SERVICES)} service certificates in:")
    print(OUTPUT_ROOT)
    fingerprint = ca_certificate.fingerprint(hashes.SHA256()).hex(":").upper()
    print(f"\nRoot CA SHA-256 fingerprint:\n{fingerprint}")
    print("\nHosts file entries:")
    for hostname in SERVICES.values():
        print(f"127.0.0.1 {hostname}")
    print("\nKeep every .key file private and out of Git.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
