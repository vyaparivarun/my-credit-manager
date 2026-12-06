"""HTTP client for an integration gateway that speaks the contract in base.py.

Recommended setup at EFL: IT runs (or already has) one internal gateway that holds every
vendor key and maps each vendor's response to this contract. This app then needs one URL
and one key, and vendor keys never sit in the app. The built-in test gateway
(/mock-gateway, see mock_gateway.py) speaks the same contract, so you can test the full
HTTP path today.

Endpoints (all POST, JSON in / JSON out, header `Authorization: Bearer <key>`):
  /v1/pan/verify      {pan, name}
  /v1/gst/details     {gstin}
  /v1/udyam/verify    {udyam}
  /v1/mca/company     {cin, pan}
  /v1/bank/penny-drop {account_number, ifsc, name}
  /v1/courts/search   {name, pan, state}
  /v1/bureau/pull     {pan, name, consent_ref, bureau}
  /v1/aa/fetch        {pan, consent_handle, months}
  /v1/people/network  {name, din, pan}
  /v1/people/screen   {name, pan, kind}
  /v1/web/presence    {name, address, state}
  /v1/web/media       {name, context}
"""
from __future__ import annotations

import logging

import httpx

from .base import SourceError

log = logging.getLogger("mcm.gateway")


class GatewaySources:
    def __init__(self, base_url: str, api_key: str, live: bool, timeout: float = 20.0,
                 transport: httpx.BaseTransport | None = None, name: str | None = None):
        if not base_url:
            raise SourceError("MCM_GATEWAY_URL is not set")
        self.live = live
        self.name = name or ("EFL integration gateway (LIVE)" if live else f"Integration gateway at {base_url} (test)")
        self._client = httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout, transport=transport,
                                    headers={"Authorization": f"Bearer {api_key}", "User-Agent": "my-credit-manager/0.2"})

    def _post(self, path: str, body: dict) -> dict:
        last: Exception | None = None
        for attempt in range(2):  # one retry on network errors / 5xx
            try:
                r = self._client.post(path, json=body)
                if r.status_code >= 500:
                    raise SourceError(f"{path}: gateway error {r.status_code}")
                if r.status_code in (401, 403):
                    raise SourceError(f"{path}: gateway refused the key ({r.status_code})")
                if r.status_code == 404:
                    return {"status": "unavailable", "reason": "not found at source"}
                r.raise_for_status()
                return r.json()
            except (httpx.TransportError, SourceError) as e:
                last = e
                if isinstance(e, SourceError) and "refused" in str(e):
                    break
                log.warning("gateway call %s failed (attempt %d): %s", path, attempt + 1, type(e).__name__)
        raise SourceError(str(last))

    def pan_verify(self, pan, name=None):
        return self._post("/v1/pan/verify", {"pan": pan, "name": name})

    def gst_details(self, gstin):
        return self._post("/v1/gst/details", {"gstin": gstin})

    def udyam_verify(self, udyam):
        return self._post("/v1/udyam/verify", {"udyam": udyam})

    def mca_company(self, cin=None, pan=None):
        return self._post("/v1/mca/company", {"cin": cin, "pan": pan})

    def penny_drop(self, account, ifsc, name=None):
        return self._post("/v1/bank/penny-drop", {"account_number": account, "ifsc": ifsc, "name": name})

    def court_search(self, name, pan=None, state=None):
        return self._post("/v1/courts/search", {"name": name, "pan": pan, "state": state})

    def bureau_pull(self, pan, name=None, consent_ref="", bureau="CIBIL"):
        return self._post("/v1/bureau/pull", {"pan": pan, "name": name, "consent_ref": consent_ref, "bureau": bureau})

    def aa_fetch(self, pan, consent_handle, months=12):
        return self._post("/v1/aa/fetch", {"pan": pan, "consent_handle": consent_handle, "months": months})

    def director_network(self, name, din=None, pan=None):
        return self._post("/v1/people/network", {"name": name, "din": din, "pan": pan})

    def screen_party(self, name, pan=None, kind="person"):
        return self._post("/v1/people/screen", {"name": name, "pan": pan, "kind": kind})

    def web_presence(self, name, address=None, state=None):
        return self._post("/v1/web/presence", {"name": name, "address": address, "state": state})

    def adverse_media(self, name, context=None):
        return self._post("/v1/web/media", {"name": name, "context": context})
