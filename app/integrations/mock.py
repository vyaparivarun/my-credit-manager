"""Mock data sources: fictional answers for the sample borrowers, shaped like real vendor data.

Used for demos and tests only. Every report run on these says so, and adds a condition to
re-run the checks on live sources before sanction. Unknown borrowers get "unavailable",
never a fake pass.
"""
from __future__ import annotations

from .base import UNAVAILABLE
from . import mock_people as MP
from .synthetic import ACCOUNTS, account_transactions, months_back


def _filings(missing=(), late=None):
    late = late or {}
    out = []
    for y, m in months_back(12):
        p = f"{y}-{m:02d}"
        out.append({"period": p, "return_type": "GSTR-3B", "status": "not_filed" if p in missing else "filed",
                    "delay_days": late.get(p, 0)})
    return out


PAN = {
    "AAKCS4821M": {"status": "valid", "name_on_record": "SHREE AMBICA POLYMERS PRIVATE LIMITED", "holder_type": "company", "aadhaar_seeded": False},
    "BKPPP7731Q": {"status": "valid", "name_on_record": "SANJAY RAMESH PATIL", "holder_type": "individual", "aadhaar_seeded": True},
    "AAJFM5520R": {"status": "valid", "name_on_record": "MEHTA TEXTILE PROCESSORS", "holder_type": "firm", "aadhaar_seeded": False},
    "AAHCR3390D": {"status": "valid", "name_on_record": "RIDDHI FOODS PRIVATE LIMITED", "holder_type": "company", "aadhaar_seeded": False},
}

GST = {
    "AAKCS4821M": {"status": "Active", "legal_name": "SHREE AMBICA POLYMERS PRIVATE LIMITED", "trade_name": "Shree Ambica Polymers",
                   "registration_date": "2017-07-01", "state": "Gujarat", "filings": _filings()},
    "BKPPP7731Q": {"status": "Active", "legal_name": "SANJAY RAMESH PATIL", "trade_name": "PATIL ENGINEERING WORKS",
                   "registration_date": "2019-02-14", "state": "Maharashtra",
                   "filings": _filings(missing=("2026-06", "2026-07"), late={"2026-03": 22, "2026-04": 35})},
    "AAJFM5520R": {"status": "Active", "legal_name": "MEHTA TEXTILE PROCESSORS", "trade_name": "Mehta Textile Processors",
                   "registration_date": "2017-07-01", "state": "Gujarat", "filings": _filings(late={"2026-09": 12})},
    "AAHCR3390D": {"status": "Active", "legal_name": "RIDDHI FOODS PRIVATE LIMITED", "trade_name": "Riddhi Foods",
                   "registration_date": "2018-04-10", "state": "Gujarat", "filings": _filings()},
}

MCA = {
    "AAKCS4821M": {"status": "Active", "cin": "U25209GJ2014PTC080117", "name": "SHREE AMBICA POLYMERS PRIVATE LIMITED",
                   "incorporation_date": "2014-06-18", "paid_up_capital": 5000000, "last_agm_date": "2026-09-28",
                   "directors": [{"din": "06811234", "name": "RAKESH PATEL", "disqualified": False},
                                 {"din": "06811235", "name": "MEENA PATEL", "disqualified": False}],
                   "charges": [{"holder": "HDFC Bank", "amount": 2500000, "status": "open", "created_on": "2023-02-11"},
                               {"holder": "Tata Capital", "amount": 1500000, "status": "open", "created_on": "2024-05-20"},
                               {"holder": "ICICI Bank", "amount": 3000000, "status": "satisfied", "created_on": "2019-08-02"}]},
    "AAHCR3390D": {"status": "Active", "cin": "U15400GJ2018PTC101552", "name": "RIDDHI FOODS PRIVATE LIMITED",
                   "incorporation_date": "2018-03-22", "paid_up_capital": 1000000, "last_agm_date": "2025-09-30",
                   "directors": [{"din": "08120455", "name": "KUNAL RATHOD", "disqualified": False},
                                 {"din": "07700911", "name": "PRAKASH RATHOD", "disqualified": True}],
                   "charges": [{"holder": "Kotak Mahindra Bank", "amount": 1800000, "status": "open", "created_on": "2023-11-03"}]},
}

BANK = {  # account number -> holder name at bank
    "50100233073307": ("SHREE AMBICA POLYMERS PVT LTD", "HDFC Bank"),
    "38801218812": ("PATIL ENGINEERING WORKS", "State Bank of India"),
    "921020045521": ("MEHTA TEXTILE PROCESSORS", "Axis Bank"),
    "4411806604": ("RIDDHI FOODS PVT LTD", "Kotak Mahindra Bank"),
}

COURTS = {
    "AAKCS4821M": [],
    "BKPPP7731Q": [{"court": "Civil Judge Sr. Div., Pune", "case_no": "SCS/1182/2021", "case_type": "Civil suit",
                    "nature": "Recovery of dues from customer", "party_role": "petitioner", "status": "disposed",
                    "filing_year": 2021, "counterparty": "Kale Fabricators"}],
    "AAJFM5520R": [{"court": "JMFC, Surat", "case_no": "CC/4471/2025", "case_type": "Criminal complaint",
                    "nature": "Cheque dishonour (NI Act s.138)", "party_role": "accused", "status": "pending",
                    "filing_year": 2025, "counterparty": "Shubh Yarn Traders"}],
    "AAHCR3390D": [],
}

BUREAU = {
    "AAKCS4821M": {"bureau": "CIBIL", "name": "Shree Ambica Polymers Pvt Ltd", "pan": "AAKCS4821M", "score": 782, "report_date": "2026-12-01",
                   "enquiries_6m": 2, "accounts": [
                       {"lender": "HDFC Bank", "type": "Term loan", "sanctioned": 2500000, "outstanding": 1400000, "emi": 35000, "status": "active", "max_dpd_12m": 0, "max_dpd_ever": 0},
                       {"lender": "Tata Capital", "type": "Machinery loan", "sanctioned": 1500000, "outstanding": 700000, "emi": 25000, "status": "active", "max_dpd_12m": 0, "max_dpd_ever": 0},
                       {"lender": "ICICI Bank", "type": "Cash credit", "sanctioned": 3000000, "outstanding": 0, "emi": 0, "status": "closed", "max_dpd_12m": 0, "max_dpd_ever": 0}]},
    "BKPPP7731Q": {"bureau": "CIBIL", "name": "Sanjay Ramesh Patil", "pan": "BKPPP7731Q", "score": 721, "report_date": "2026-12-01", "enquiries_6m": 8,
                   "accounts": [
                       {"lender": "Bajaj Finance", "type": "Business loan", "sanctioned": 1200000, "outstanding": 650000, "emi": 31000, "status": "active", "max_dpd_12m": 15, "max_dpd_ever": 15},
                       {"lender": "SBI", "type": "Credit card", "sanctioned": 200000, "outstanding": 60000, "emi": 0, "status": "active", "max_dpd_12m": 0, "max_dpd_ever": 0}]},
    # Live pull shows the QuickFund loan the uploaded copy left out.
    "AAJFM5520R": {"bureau": "CIBIL", "name": "Mehta Textile Processors", "pan": "AAJFM5520R", "score": 738, "report_date": "2026-12-01", "enquiries_6m": 4,
                   "accounts": [
                       {"lender": "Axis Bank", "type": "Term loan", "sanctioned": 3000000, "outstanding": 1900000, "emi": 52000, "status": "active", "max_dpd_12m": 0, "max_dpd_ever": 0},
                       {"lender": "QuickFund Finserv", "type": "Business loan", "sanctioned": 1500000, "outstanding": 1250000, "emi": 41000, "status": "active", "max_dpd_12m": 0, "max_dpd_ever": 0}]},
    # Live pull: real score is far lower, with a settled loan. The uploaded PDF said 791 and clean.
    "AAHCR3390D": {"bureau": "CIBIL", "name": "Riddhi Foods Pvt Ltd", "pan": "AAHCR3390D", "score": 641, "report_date": "2026-12-01", "enquiries_6m": 7,
                   "accounts": [
                       {"lender": "Kotak Mahindra Bank", "type": "Working capital", "sanctioned": 1800000, "outstanding": 1100000, "emi": 28000, "status": "active", "max_dpd_12m": 32, "max_dpd_ever": 32},
                       {"lender": "Lendingkart", "type": "Business loan", "sanctioned": 900000, "outstanding": 820000, "emi": 33000, "status": "active", "max_dpd_12m": 0, "max_dpd_ever": 0},
                       {"lender": "Capital Float", "type": "Business loan", "sanctioned": 600000, "outstanding": 0, "emi": 0, "status": "settled", "max_dpd_12m": 0, "max_dpd_ever": 120}]},
}


def _norm(s):
    return " ".join(str(s or "").upper().replace("PRIVATE", "PVT").replace("LIMITED", "LTD").replace(".", "").split())


class MockSources:
    name = "TEST server (fictional data)"
    live = False

    def pan_verify(self, pan, name=None):
        rec = PAN.get((pan or "").upper())
        if not rec:
            return {**UNAVAILABLE, "reason": "no test data for this PAN"}
        nm = rec["name_on_record"]
        return {**rec, "name_match": (not name) or _norm(name) in _norm(nm) or _norm(nm) in _norm(name)
                or len(set(_norm(name).split()) & set(_norm(nm).split())) >= 2}

    def gst_details(self, gstin):
        g = (gstin or "").upper()
        return GST.get(g[2:12], {**UNAVAILABLE, "reason": "no test data for this GSTIN"})

    def udyam_verify(self, udyam):
        return {**UNAVAILABLE, "reason": "no test data for this Udyam number"}

    def mca_company(self, cin=None, pan=None):
        if pan and pan.upper() in MCA:
            return MCA[pan.upper()]
        for rec in MCA.values():
            if cin and rec["cin"] == cin:
                return rec
        return {**UNAVAILABLE, "reason": "no test data for this company"}

    def penny_drop(self, account, ifsc, name=None):
        rec = BANK.get(str(account or "").strip())
        if not rec:
            return {**UNAVAILABLE, "reason": "no test data for this account"}
        holder, bank = rec
        return {"account_exists": True, "name_at_bank": holder, "bank": bank,
                "name_match": (not name) or len(set(_norm(name).split()) & set(_norm(holder).split())) >= 2}

    def court_search(self, name, pan=None, state=None):
        if (pan or "").upper() in COURTS:
            return {"cases": COURTS[pan.upper()]}
        return {**UNAVAILABLE, "reason": "no test data for this party"}

    def bureau_pull(self, pan, name=None, consent_ref="", bureau="CIBIL"):
        return BUREAU.get((pan or "").upper(), {**UNAVAILABLE, "reason": "no test data for this PAN"})

    def aa_fetch(self, pan, consent_handle, months=12):
        pan = (pan or "").upper()
        if pan not in ACCOUNTS:
            return {**UNAVAILABLE, "reason": "no test data for this PAN"}
        a = ACCOUNTS[pan]
        m = months_back(months)
        return {"account_holder": a["holder"], "bank": a["bank"], "account_last4": a["last4"],
                "period_from": f"{m[0][0]}-{m[0][1]:02d}-01", "period_to": "2026-11-30",
                "transactions": account_transactions(pan, months), "source": "account_aggregator"}

    # --- investigator ----------------------------------------------------
    def director_network(self, name, din=None, pan=None):
        k = MP.key(name)
        if k not in MP.NETWORK:
            return {**UNAVAILABLE, "reason": "no test data for this person"}
        return {"companies": MP.NETWORK[k]}

    def screen_party(self, name, pan=None, kind="person"):
        rec = MP.SCREEN.get(MP.key(name))
        return dict(rec) if rec else {**UNAVAILABLE, "reason": "no test data for this name"}

    def web_presence(self, name, address=None, state=None):
        rec = MP.PRESENCE.get(MP.key(name))
        return dict(rec) if rec else {**UNAVAILABLE, "reason": "no test data for this business"}

    def adverse_media(self, name, context=None):
        k = MP.key(name)
        if k not in MP.MEDIA and k not in MP.SCREEN:
            return {**UNAVAILABLE, "reason": "no test data for this name"}
        return {"articles": MP.MEDIA.get(k, [])}
