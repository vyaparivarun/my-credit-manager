"""A test gateway that serves the mock data over HTTP using the gateway contract.

Mounted at /mock-gateway when MCM_ENABLE_MOCK_GATEWAY=true. Lets you test the real
HTTP path (auth, timeouts, errors) without any vendor. Never enable it in production.
"""
from __future__ import annotations

import os
import secrets

from fastapi import APIRouter, Header, HTTPException

from .mock import MockSources

router = APIRouter()
_m = MockSources()


def _auth(authorization: str | None):
    key = os.getenv("MCM_MOCK_GATEWAY_KEY", "test-key")
    if not authorization or not secrets.compare_digest(authorization, f"Bearer {key}"):
        raise HTTPException(401, "bad key")


@router.post("/v1/pan/verify")
def pan(body: dict, authorization: str | None = Header(None)):
    _auth(authorization); return _m.pan_verify(body.get("pan"), body.get("name"))


@router.post("/v1/gst/details")
def gst(body: dict, authorization: str | None = Header(None)):
    _auth(authorization); return _m.gst_details(body.get("gstin"))


@router.post("/v1/udyam/verify")
def udyam(body: dict, authorization: str | None = Header(None)):
    _auth(authorization); return _m.udyam_verify(body.get("udyam"))


@router.post("/v1/mca/company")
def mca(body: dict, authorization: str | None = Header(None)):
    _auth(authorization); return _m.mca_company(body.get("cin"), body.get("pan"))


@router.post("/v1/bank/penny-drop")
def penny(body: dict, authorization: str | None = Header(None)):
    _auth(authorization); return _m.penny_drop(body.get("account_number"), body.get("ifsc"), body.get("name"))


@router.post("/v1/courts/search")
def courts(body: dict, authorization: str | None = Header(None)):
    _auth(authorization); return _m.court_search(body.get("name"), body.get("pan"), body.get("state"))


@router.post("/v1/bureau/pull")
def bureau(body: dict, authorization: str | None = Header(None)):
    _auth(authorization)
    if not body.get("consent_ref"):
        raise HTTPException(400, "consent_ref required")
    return _m.bureau_pull(body.get("pan"), body.get("name"), body.get("consent_ref"), body.get("bureau", "CIBIL"))


@router.post("/v1/aa/fetch")
def aa(body: dict, authorization: str | None = Header(None)):
    _auth(authorization)
    if not body.get("consent_handle"):
        raise HTTPException(400, "consent_handle required")
    return _m.aa_fetch(body.get("pan"), body.get("consent_handle"), int(body.get("months", 12)))


@router.post("/v1/people/network")
def network(body: dict, authorization: str | None = Header(None)):
    _auth(authorization); return _m.director_network(body.get("name"), body.get("din"), body.get("pan"))


@router.post("/v1/people/screen")
def screen(body: dict, authorization: str | None = Header(None)):
    _auth(authorization); return _m.screen_party(body.get("name"), body.get("pan"), body.get("kind", "person"))


@router.post("/v1/web/presence")
def presence(body: dict, authorization: str | None = Header(None)):
    _auth(authorization); return _m.web_presence(body.get("name"), body.get("address"), body.get("state"))


@router.post("/v1/web/media")
def media(body: dict, authorization: str | None = Header(None)):
    _auth(authorization); return _m.adverse_media(body.get("name"), body.get("context"))
