"""Investigator, decision hat, supervisor trace and the sales re-upload loop."""
import dataclasses
from datetime import date
from pathlib import Path

import pytest

import app.orchestrator as orch
from app.integrations.mock import MockSources
from app.orchestrator import run_case

SAMPLES = Path(__file__).resolve().parent.parent / "samples"
TODAY = date(2026, 12, 5)


def load(case):
    return [(p.name, p.read_bytes()) for p in sorted((SAMPLES / case).iterdir()) if p.is_file()]


def codes(run):
    return {f.code for r in run.reports for f in r.findings}


@pytest.fixture(scope="module")
def runs():
    m = MockSources()
    return {c: run_case(load(c), mode="offline", today=TODAY, save=False, sources=m)[0]
            for c in ("case_a_good", "case_b_pending", "case_c_decline", "case_d_tampered")}


def inv(run):
    return next(r for r in run.reports if r.agent == "investigator")


# ── investigator ─────────────────────────────────────────────────────────────
def test_people_map_built_from_mca_and_application(runs):
    people = {p["name"]: p for p in inv(runs["case_a_good"]).metrics["people_map"]}
    assert set(people) == {"Rakesh Patel", "Meena Patel"}        # applicant + MCA director merged, not duplicated
    assert people["Rakesh Patel"]["role"] == "Director"
    assert any("Ambica Packaging" in c for c in people["Rakesh Patel"]["companies"])
    assert {"INV_SCREEN_CLEAN", "INV_PRESENCE_OK"} <= codes(runs["case_a_good"])


def test_pep_link_and_group_default(runs):
    c = codes(runs["case_c_decline"])
    assert {"INV_PEP_LINKED", "INV_RELATED_DEFAULT", "INV_ADVERSE_MEDIA"} <= c
    group = [f for f in inv(runs["case_c_decline"]).findings if f.code == "INV_RELATED_DEFAULT"]
    assert len(group) == 1 and "Hitesh" in group[0].detail and "Jignesh" in group[0].detail


def test_related_installer_and_struck_off_company(runs):
    c = codes(runs["case_d_tampered"])
    assert {"INV_RELATED_EPC", "INV_RELATED_DEFAULT", "INV_ADDRESS_CONCERN"} <= c
    badges = {p["name"]: p["badges"] for p in inv(runs["case_d_tampered"]).metrics["people_map"]}
    assert "RUNS THE INSTALLER" in badges["Kunal Rathod"]
    assert {"DISQUALIFIED", "GROUP RISK"} <= set(badges["Prakash Rathod"])


def test_sanctions_hit_declines():
    class Hit(MockSources):
        def screen_party(self, name, pan=None, kind="person"):
            r = super().screen_party(name, pan, kind)
            if name == "Rakesh Patel":
                r = {**r, "sanctions": [{"list": "UN consolidated (test)", "match_score": 0.94}]}
            return r
    r = run_case(load("case_a_good"), mode="offline", today=TODAY, save=False, sources=Hit())[0]
    assert "INV_SANCTIONS" in codes(r)
    assert r.decision.recommendation.value == "DECLINE"


def test_pep_needs_senior_authority():
    class Pep(MockSources):
        def screen_party(self, name, pan=None, kind="person"):
            r = super().screen_party(name, pan, kind)
            if name == "Rakesh Patel":
                r = {**r, "pep": {"is_pep": True, "relation": "self", "position": "Sitting MLA (test)"}}
            return r
    r = run_case(load("case_a_good"), mode="offline", today=TODAY, save=False, sources=Pep())[0]
    assert "INV_PEP" in codes(r)
    assert r.decision.recommendation.value == "REFER_FOR_DEVIATION"
    assert r.decision.approving_authority == "Chief Credit Officer"


def test_investigator_off_without_sources():
    r = run_case(load("case_a_good"), mode="offline", today=TODAY, save=False, sources=None)[0]
    assert inv(r).findings == []


# ── decision hat ─────────────────────────────────────────────────────────────
def test_grade_rate_and_authority(runs):
    d = runs["case_a_good"].decision
    assert d.grade == "B" and d.proposed_rate == 11.5
    assert d.approving_authority == "Regional Credit Head"      # ₹36.8 L is above the branch limit
    assert sum(d.score_breakdown.values()) == d.score


def test_declines_have_no_rate_or_approver(runs):
    for c in ("case_c_decline", "case_d_tampered"):
        d = runs[c].decision
        assert d.recommendation.value == "DECLINE" and d.approving_authority is None


def test_deviations_deduplicated(runs):
    devs = runs["case_c_decline"].decision.deviations
    assert len(devs) == len(set(devs))


# ── supervisor ───────────────────────────────────────────────────────────────
def test_trace_walks_every_hat_in_order(runs):
    hats = [t.hat for t in runs["case_a_good"].trace]
    assert hats == ["Receiver", "Verifier", "Checker", "Investigator", "Bureau reader", "Asset judge",
                    "Banker", "Analyst", "Gatekeeper", "Decision-maker", "Writer", "Sales coordinator"]
    assert [t.stage for t in runs["case_a_good"].trace][:3] == ["before"] * 3


# ── sales coordinator loop ───────────────────────────────────────────────────
@pytest.fixture()
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(orch, "settings", dataclasses.replace(orch.settings, runs_dir=tmp_path))
    return tmp_path


def test_sales_upload_resolves_requests(store):
    m = MockSources()
    v1, _ = run_case(load("case_b_pending"), mode="offline", today=TODAY, sources=m)
    asked = {r.item for r in v1.requests if r.status == "requested"}
    assert any("Aadhaar" in a for a in asked) and any("roof" in a for a in asked)
    new = [
        ("aadhaar_proprietor.txt", b"DOC_TYPE: aadhaar\nname: Sanjay Ramesh Patil\naadhaar_last4: '7712'\n"),
        ("property_ownership.txt", b"DOC_TYPE: property_proof\nowner_name: Sanjay Ramesh Patil\nownership: owned\n"),
        ("financials_itr.txt", (SAMPLES / "case_b_pending" / "financials_itr.txt").read_bytes().replace(
            b"years:\n", b"years:\n- fy: FY2024-25\n  turnover: 12800000\n  net_profit: 980000\n  depreciation: 170000\n  interest: 150000\n", 1)),
    ]
    v2 = orch.add_documents(v1.run_id, new, mode="offline", today=TODAY, sources=m)
    assert v2.version == 2 and v2.parent_run_id == v1.run_id
    received = {r.item for r in v2.requests if r.status == "received"}
    assert any("Aadhaar" in x for x in received) and any("roof" in x for x in received) and any("2 years" in x for x in received)
    assert v2.decision.recommendation.value != "PENDING_DOCUMENTS"
    assert "received since v1" in v2.trace[-1].summary
    # files carried over, home list shows only the latest version
    assert len(orch.load_files(v2.run_id)) == len(orch.load_files(v1.run_id)) + 2
    rows = orch.list_runs()
    assert [r["run_id"] for r in rows] == [v2.run_id]
    assert [h["version"] for h in orch.history(v2.run_id)] == [2, 1]
    assert orch.children(v1.run_id) == v2.run_id
