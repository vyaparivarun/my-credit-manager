from datetime import date
from pathlib import Path

import pytest

from app.orchestrator import run_case

SAMPLES = Path(__file__).resolve().parent.parent / "samples"
TODAY = date(2026, 12, 5)


def load(case):
    return [(p.name, p.read_bytes()) for p in sorted((SAMPLES / case).iterdir()) if p.is_file()]


def codes(run):
    return {f.code for r in run.reports for f in r.findings}


@pytest.fixture(scope="module")
def runs():
    return {c: run_case(load(c), mode="offline", today=TODAY, save=False, sources=None)[0]
            for c in ("case_a_good", "case_b_pending", "case_c_decline", "case_d_tampered")}


def test_good_case_is_approvable(runs):
    r = runs["case_a_good"]
    assert r.decision.recommendation.value == "APPROVE_WITH_CONDITIONS"
    assert r.decision.recommended_amount == 3680000
    assert {"SOL_PRICE_FAIR", "SOL_MARGIN_TRACED", "FIN_DSCR_OK", "BUR_CLEAN", "DOC_COMPLETE"} <= codes(r)
    assert not any(f.severity.value in ("red", "critical") for rep in r.reports for f in rep.findings)
    assert r.missing_docs == []


def test_pending_case_lists_missing_docs_and_restricts_amount(runs):
    r = runs["case_b_pending"]
    assert r.decision.recommendation.value == "PENDING_DOCUMENTS"
    missing = " ".join(r.missing_docs).lower()
    for word in ("aadhaar", "roof", "12 months", "2 years"):
        assert word in missing
    assert r.decision.recommended_amount == pytest.approx(2200000)
    assert {"SOL_PRICE_HIGH", "SOL_LTV_EXCEEDED", "BUR_DPD_MINOR", "BUR_ENQUIRIES_HIGH", "SOL_LOAD_BELOW_CAPACITY"} <= codes(r)
    assert "KYC_NAME_MISMATCH" not in codes(r)  # proprietor's own name on PAN is fine


def test_decline_case_catches_the_fraud_pattern(runs):
    r = runs["case_c_decline"]
    assert r.decision.recommendation.value == "DECLINE"
    assert r.decision.recommended_amount is None
    c = codes(r)
    assert {"SOL_MARGIN_ROUND_TRIP", "SOL_PRICE_PADDED", "BNK_UNDISCLOSED_EMI", "SOL_LEASE_SHORT", "SOL_LOW_CONTRIBUTION"} <= c
    assert "SOL_MARGIN_TRACED" not in c
    rule_ids = " ".join(r.decision.reasons)
    assert "R-SOL-16" in rule_ids


def test_every_flag_maps_to_a_policy_rule(runs):
    from app.config import settings
    from app.policy import load_policy
    rules = load_policy(settings.policy_file)["_rules_by_code"]
    for r in runs.values():
        for rep in r.reports:
            for f in rep.findings:
                if f.severity.value in ("amber", "red", "critical"):
                    assert f.code in rules, f"{f.code} has no explicit policy rule"


def test_same_input_same_answer():
    a = run_case(load("case_c_decline"), mode="offline", today=TODAY, save=False, sources=None)[0]
    b = run_case(load("case_c_decline"), mode="offline", today=TODAY, save=False, sources=None)[0]
    assert a.decision.model_dump() == b.decision.model_dump()


def test_cam_contains_recommendation_and_masks_pan(runs):
    cam = runs["case_a_good"].cam_markdown
    assert "Recommend APPROVAL WITH CONDITIONS" in cam
    assert "AAKCS4821M" not in cam
    assert "PLACEHOLDER" in cam


def test_empty_upload_is_pending_not_crash():
    run, msg = run_case([("random.txt", b"hello world")], mode="offline", today=TODAY, save=False, sources=None)
    assert run.decision.recommendation.value == "PENDING_DOCUMENTS"
    assert "random.txt" in " ".join(run.missing_docs)


def test_gemini_mode_without_key_falls_back(monkeypatch):
    run, _ = run_case(load("case_a_good"), mode="gemini", today=TODAY, save=False, sources=None)
    # every demo doc still read, with a note that Gemini failed
    assert all(d.doc_type.value != "unknown" for d in run.documents)
    assert all(any("Gemini read failed" in n for n in d.notes) for d in run.documents)
    assert "template" in run.cam_markdown


def test_stale_bureau_flagged():
    run = run_case(load("case_a_good"), mode="offline", today=date(2027, 3, 1), save=False, sources=None)[0]
    assert "BUR_STALE" in codes(run)


def test_missing_financials_requested_once():
    run, _ = run_case([("loan_application.txt", b"DOC_TYPE: loan_application\nentity_name: X Pvt Ltd\n")], mode="offline", today=TODAY, save=False, sources=None)
    fin = [m for m in run.missing_docs if "financials" in m.lower()]
    assert len(fin) == 1, fin
