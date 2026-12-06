"""Source checks: mock data, the HTTP gateway path, consent, tampering and failures."""
from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.integrations.gateway import GatewaySources
from app.integrations.mock import MockSources
from app.integrations.mock_gateway import router
from app.orchestrator import run_case

SAMPLES = Path(__file__).resolve().parent.parent / "samples"
TODAY = date(2026, 12, 5)


def load(case, drop=(), edit=None):
    out = []
    for p in sorted((SAMPLES / case).iterdir()):
        if p.is_file() and p.name not in drop:
            data = p.read_bytes()
            if edit and p.name in edit:
                data = edit[p.name](data)
            out.append((p.name, data))
    return out


def codes(run):
    return {f.code for r in run.reports for f in r.findings}


def run(case, sources, **kw):
    return run_case(load(case, **kw), mode="offline", today=TODAY, save=False, sources=sources)[0]


@pytest.fixture(scope="module")
def mock_runs():
    m = MockSources()
    return {c: run(c, m) for c in ("case_a_good", "case_b_pending", "case_c_decline", "case_d_tampered")}


def test_good_case_all_checks_pass(mock_runs):
    r = mock_runs["case_a_good"]
    assert {"VER_PAN_OK", "VER_GST_OK", "VER_MCA_ACTIVE", "VER_ACCOUNT_OK", "VER_COURT_CLEAN",
            "VER_BUREAU_LIVE", "VER_STATEMENT_LIVE"} <= codes(r)
    assert "KYC_NOT_SOURCE_VERIFIED" not in codes(r)
    # test data must never look like a clean live approval
    assert "VER_TEST_SOURCES" in codes(r)
    assert r.decision.recommendation.value == "APPROVE_WITH_CONDITIONS"
    assert any("live sources" in c for c in r.decision.conditions)
    assert r.sources_live is False and "TEST" in r.sources


def test_live_docs_replace_uploads(mock_runs):
    r = mock_runs["case_a_good"]
    live = [d for d in r.documents if d.filename.startswith("[live]")]
    assert {d.doc_type.value for d in live} == {"bureau_report", "bank_statement"}
    uploaded_stmt = next(d for d in r.documents if d.filename == "bank_statement_hdfc.csv")
    assert uploaded_stmt.superseded_by.startswith("[live] Account Aggregator")


def test_aa_fills_short_statement(mock_runs):
    r = mock_runs["case_b_pending"]
    assert "BNK_PERIOD_SHORT" not in codes(r)
    assert not any("12 months" in m for m in r.missing_docs)
    assert "VER_GST_FILING_GAPS" in codes(r)
    assert "VER_PAN_NAME_MISMATCH" not in codes(r)  # proprietor's PAN is in their own name


def test_hidden_loan_and_court_case(mock_runs):
    r = mock_runs["case_c_decline"]
    c = codes(r)
    assert "VER_BUREAU_TAMPERED" in c and "VER_COURT_SERIOUS" in c
    # the hidden QuickFund EMI is now in the DSCR via the live bureau
    bureau = next(x for x in r.reports if x.agent == "bureau")
    assert bureau.metrics["existing_emi_monthly"] == 93000


def test_tampered_uploads_are_caught(mock_runs):
    r = mock_runs["case_d_tampered"]
    c = codes(r)
    assert {"VER_BUREAU_TAMPERED", "VER_STATEMENT_TAMPERED", "VER_DIRECTOR_DISQUALIFIED", "BUR_SCORE_LOW", "BUR_DEROG"} <= c
    assert r.decision.recommendation.value == "DECLINE"
    assert "R-VER-21" in " ".join(r.decision.reasons) and "R-VER-22" in " ".join(r.decision.reasons)


def test_tampered_case_looks_clean_without_sources():
    r = run("case_d_tampered", None)
    assert r.decision.recommendation.value != "DECLINE"   # why the APIs matter


def test_no_consent_means_no_bureau_or_aa_call():
    class Spy(MockSources):
        calls = []
        def bureau_pull(self, *a, **k):
            self.calls.append("bureau"); return super().bureau_pull(*a, **k)
        def aa_fetch(self, *a, **k):
            self.calls.append("aa"); return super().aa_fetch(*a, **k)
    strip = lambda b: b.replace(b"bureau_consent_ref:", b"x_bureau:").replace(b"aa_consent_handle:", b"x_aa:")
    spy = Spy()
    r = run("case_a_good", spy, edit={"loan_application.txt": strip})
    assert spy.calls == []
    assert {"VER_NO_CONSENT_BUREAU", "VER_NO_CONSENT_AA"} <= codes(r)
    assert any("consent" in m.lower() for m in r.missing_docs)


def test_unknown_borrower_is_not_verified_never_passed():
    edit = {"loan_application.txt": lambda b: b.replace(b"AAKCS4821M", b"ZZZPZ9999Z")}
    r = run("case_a_good", MockSources(), edit=edit)
    c = codes(r)
    assert "VER_NOT_VERIFIED" in c and "VER_PAN_OK" not in c


def test_source_outage_degrades_safely():
    class Down(MockSources):
        def __getattribute__(self, name):
            if name in ("pan_verify", "gst_details", "mca_company", "penny_drop", "court_search", "bureau_pull", "aa_fetch"):
                def boom(*a, **k):
                    raise TimeoutError("vendor timeout")
                return boom
            return super().__getattribute__(name)
    r = run("case_a_good", Down())
    assert "VER_SOURCE_ERROR" in codes(r)
    assert r.decision.recommendation.value in ("APPROVE_WITH_CONDITIONS", "REFER_FOR_DEVIATION")
    assert any("Retry" in c for c in r.decision.conditions)


def test_missing_bank_details_requested():
    r = run("case_a_good", MockSources(), edit={"loan_application.txt": lambda b: b.replace(b"ifsc:", b"x_ifsc:")})
    assert any("IFSC" in m for m in r.missing_docs)


# --- HTTP gateway path -------------------------------------------------------
@pytest.fixture()
def gateway(monkeypatch):
    monkeypatch.setenv("MCM_MOCK_GATEWAY_KEY", "k123")
    app = FastAPI()
    app.include_router(router, prefix="/mock-gateway")
    tc = TestClient(app)

    def handler(request: httpx.Request) -> httpx.Response:   # real HTTP request objects, served by the test gateway
        resp = tc.request(request.method, request.url.path, content=request.content, headers=dict(request.headers))
        return httpx.Response(resp.status_code, headers=resp.headers, content=resp.content)

    return lambda key: GatewaySources("http://testserver/mock-gateway", key, live=False, transport=httpx.MockTransport(handler))


def test_gateway_http_path_matches_in_process(gateway, mock_runs):
    r = run("case_d_tampered", gateway("k123"))
    assert r.decision.model_dump() == mock_runs["case_d_tampered"].decision.model_dump()


def test_gateway_bad_key_is_flagged_not_passed(gateway):
    r = run("case_a_good", gateway("wrong"))
    c = codes(r)
    assert "VER_SOURCE_ERROR" in c and "VER_PAN_OK" not in c


def test_gateway_requires_consent_server_side(gateway):
    g = gateway("k123")
    with pytest.raises(Exception):
        g.bureau_pull("AAKCS4821M", "x", "")
