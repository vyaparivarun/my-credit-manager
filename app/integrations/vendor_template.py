"""Template for connecting a vendor directly (if EFL doesn't run a gateway).

Copy this file per vendor, e.g. `kyc_vendor.py`, fill in the endpoints and field mapping
from that vendor's API documentation, and set MCM_SOURCES=vendor. Test in the vendor's
sandbox first. Keep keys in environment variables or EFL's secret store, never in code.

Typical split at an NBFC (names depend on EFL's contracts):
  - one KYC/verification vendor  -> pan_verify, gst_details, udyam_verify, mca_company,
                                    penny_drop, court_search
  - EFL's bureau membership      -> bureau_pull (CIBIL / Experian / CRIF / Equifax)
  - EFL's Account Aggregator TSP -> aa_fetch (consent request, then fetch of FI data)
"""
from __future__ import annotations

import os

import httpx

from .base import SourceError


class VendorSources:  # pragma: no cover - filled in during integration
    name = "Vendor APIs (LIVE)"
    live = True

    def __init__(self):
        self.kyc = httpx.Client(base_url=os.environ.get("KYC_VENDOR_URL", ""), timeout=20,
                                headers={"Authorization": f"Bearer {os.environ.get('KYC_VENDOR_KEY', '')}"})

    def _todo(self, what: str):
        raise SourceError(f"{what}: map this to the vendor's API (see vendor docs)")

    def pan_verify(self, pan, name=None):
        # r = self.kyc.post("<vendor PAN endpoint>", json={...}); d = r.json()
        # return {"status": ..., "name_on_record": ..., "name_match": ..., "holder_type": ..., "aadhaar_seeded": ...}
        self._todo("PAN verification")

    def gst_details(self, gstin):
        self._todo("GSTIN details + filing history")

    def udyam_verify(self, udyam):
        self._todo("Udyam verification")

    def mca_company(self, cin=None, pan=None):
        self._todo("MCA company master + directors + charges")

    def penny_drop(self, account, ifsc, name=None):
        self._todo("Penny-drop bank account verification")

    def court_search(self, name, pan=None, state=None):
        self._todo("Court records search")

    def bureau_pull(self, pan, name=None, consent_ref="", bureau="CIBIL"):
        self._todo("Bureau pull via EFL's membership")

    def aa_fetch(self, pan, consent_handle, months=12):
        self._todo("Account Aggregator data fetch")

    def director_network(self, name, din=None, pan=None):
        self._todo("Director / partner network (MCA data via KYC vendor)")

    def screen_party(self, name, pan=None, kind="person"):
        self._todo("PEP, sanctions, wilful-defaulter and RBI list screening (AML vendor)")

    def web_presence(self, name, address=None, state=None):
        self._todo("Online presence (use web_research.GeminiWebResearch or a vendor)")

    def adverse_media(self, name, context=None):
        self._todo("Adverse-media screening (AML vendor or web_research.GeminiWebResearch)")
