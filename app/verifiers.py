"""Verification sources (PAN, GSTIN, Udyam, bank account, bureau, Account Aggregator).

`OfflineVerifier` only checks formats and checksums, so results are marked
"format check only" and never count as verified with the source.

To go live, implement `ProviderVerifier` against the vendor EFL already contracts
(e.g. a KYC aggregator for PAN/GSTIN/Udyam/MCA/penny-drop, EFL's own bureau membership,
and an Account Aggregator for bank statements). Keep the same return shapes and the
agents won't need to change. Never call these from a personal account with real data.
"""
from __future__ import annotations

import re
from typing import Protocol

PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
UDYAM_RE = re.compile(r"^UDYAM-[A-Z]{2}-[0-9]{2}-[0-9]{7}$")
_GST_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

PAN_HOLDER_TYPES = {
    "P": "individual", "C": "company", "F": "firm/LLP", "H": "HUF", "A": "AOP", "T": "trust",
    "B": "BOI", "L": "local authority", "J": "artificial juridical person", "G": "government",
}

GST_STATE_CODES = {
    "24": "Gujarat", "27": "Maharashtra", "29": "Karnataka", "33": "Tamil Nadu", "08": "Rajasthan",
    "09": "Uttar Pradesh", "07": "Delhi", "06": "Haryana", "23": "Madhya Pradesh", "36": "Telangana",
    "37": "Andhra Pradesh", "19": "West Bengal", "03": "Punjab", "32": "Kerala", "30": "Goa",
}


def gstin_checksum_ok(gstin: str) -> bool:
    gstin = (gstin or "").upper().strip()
    if not GSTIN_RE.match(gstin):
        return False
    total = 0
    for i, ch in enumerate(gstin[:14]):
        product = _GST_CHARS.index(ch) * (1 if i % 2 == 0 else 2)
        total += product // 36 + product % 36
    check = (36 - total % 36) % 36
    return _GST_CHARS[check] == gstin[14]


def gstin_with_checksum(first14: str) -> str:
    """Helper for building valid test GSTINs."""
    total = 0
    for i, ch in enumerate(first14):
        product = _GST_CHARS.index(ch) * (1 if i % 2 == 0 else 2)
        total += product // 36 + product % 36
    return first14 + _GST_CHARS[(36 - total % 36) % 36]


class Verifier(Protocol):
    name: str

    def verify_pan(self, pan: str, name: str | None = None) -> dict: ...
    def verify_gstin(self, gstin: str) -> dict: ...
    def verify_udyam(self, udyam: str) -> dict: ...


class OfflineVerifier:
    name = "offline (format check only)"

    def verify_pan(self, pan: str, name: str | None = None) -> dict:
        pan = (pan or "").upper().strip()
        ok = bool(PAN_RE.match(pan))
        return {
            "format_ok": ok,
            "holder_type": PAN_HOLDER_TYPES.get(pan[3]) if ok else None,
            "verified_with_source": False,
            "source": self.name,
        }

    def verify_gstin(self, gstin: str) -> dict:
        g = (gstin or "").upper().strip()
        ok = gstin_checksum_ok(g)
        return {
            "format_ok": ok,
            "state": GST_STATE_CODES.get(g[:2]) if ok else None,
            "embedded_pan": g[2:12] if ok else None,
            "verified_with_source": False,
            "source": self.name,
        }

    def verify_udyam(self, udyam: str) -> dict:
        return {"format_ok": bool(UDYAM_RE.match((udyam or "").upper().strip())),
                "verified_with_source": False, "source": self.name}


class ProviderVerifier(OfflineVerifier):  # pragma: no cover - wired up during integration
    """Fill in with EFL's contracted vendor. Run format checks first, then call the API."""
    name = "provider"

    def __init__(self, base_url: str, api_key: str):
        self.base_url, self.api_key = base_url, api_key

    def verify_pan(self, pan: str, name: str | None = None) -> dict:
        raise NotImplementedError("Connect EFL's PAN verification vendor here (sandbox first).")

    def verify_gstin(self, gstin: str) -> dict:
        raise NotImplementedError("Connect EFL's GSTIN lookup vendor (or GSP) here.")


def get_verifier(kind: str) -> Verifier:
    return OfflineVerifier()
