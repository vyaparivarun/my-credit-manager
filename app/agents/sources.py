"""Source-check agent: confirms the file against the issuing sources.

PAN, GST (status + filing history), Udyam, MCA (company, directors, charges), penny drop,
court records, a live bureau pull and an Account Aggregator bank statement.

The live bureau report and AA statement REPLACE the uploaded copies for every later agent,
and any difference between the upload and the source is flagged as possible tampering.
Bureau and AA calls run only when the borrower's consent reference is on file.
"""
from __future__ import annotations

from collections import defaultdict

from ..models import AgentReport, DocType as D, Document, Severity as S
from .base import Agent, Context, inr, names_match, num, to_date

SERIOUS_CASE_WORDS = ("138", "cheque", "recovery", "sarfaesi", "insolvency", "ibc", "drt", "winding", "fraud", "debt")
MCA_ENTITIES = ("pvt_ltd", "public_ltd", "llp")


class SourcesAgent(Agent):
    name = "sources"
    title = "Source checks (PAN, GST, MCA, bank, courts, bureau, AA)"

    def run(self, ctx: Context) -> AgentReport:
        r = AgentReport(agent=self.name)
        src = ctx.sources
        if src is None:
            r.summary = "Source checks are switched off (format checks only)."
            return r
        r.metrics["source"] = src.name
        if not src.live:
            r.findings.append(self.finding("VER_TEST_SOURCES", S.AMBER, "Checks ran on TEST data, not live sources",
                                           f"Answered by: {src.name}. Re-run on EFL's live sources before sanction."))

        a = lambda k: ctx.f(D.LOAN_APPLICATION, k)  # noqa: E731
        pan = str(a("pan") or ctx.f(D.PAN_CARD, "pan") or "").upper()
        gstin = str(a("gstin") or ctx.f(D.GST_CERTIFICATE, "gstin") or "").upper()
        entity = a("entity_name") or ctx.f(D.GST_CERTIFICATE, "legal_name")
        person = a("applicant_name")
        constitution = str(a("constitution") or "").lower()
        state = a("site_state")
        done: list[str] = []

        def call(label, fn, *args):
            try:
                res = fn(*args)
            except Exception as e:  # network, auth or vendor error
                r.findings.append(self.finding("VER_SOURCE_ERROR", S.AMBER, f"{label}: source check failed",
                                               f"{type(e).__name__}: {str(e)[:160]}. Not verified."))
                return None
            if not isinstance(res, dict) or res.get("status") == "unavailable":
                reason = res.get("reason", "") if isinstance(res, dict) else ""
                r.findings.append(self.finding("VER_NOT_VERIFIED", S.AMBER, f"{label}: no answer from source", reason))
                return None
            done.append(label)
            return res

        # Bureau first: MCA charges are compared with bureau lenders.
        self._bureau(ctx, r, call, pan, entity)
        if pan:
            self._pan(r, call(f"PAN {pan[:2]}…{pan[-2:]}", src.pan_verify, pan, person if constitution == "proprietorship" else (entity or person)), entity, person)
        if gstin:
            self._gst(r, call("GSTIN", src.gst_details, gstin), entity, person)
        udyam = a("udyam_number") or ctx.f(D.UDYAM, "udyam_number")
        if udyam:
            res = call("Udyam", src.udyam_verify, str(udyam))
            if res:
                if res.get("status") == "valid":
                    r.findings.append(self.finding("VER_UDYAM_OK", S.GREEN, f"Udyam valid ({res.get('category', '')})"))
                else:
                    r.findings.append(self.finding("VER_UDYAM_INVALID", S.AMBER, "Udyam number not found at source"))
        if constitution in MCA_ENTITIES:
            self._mca(ctx, r, call("MCA", src.mca_company, a("cin"), pan))
        self._penny(r, call, src, a("bank_account_number"), a("ifsc"), entity, person)
        if entity:
            self._courts(r, call("Court records", src.court_search, entity, pan, state))
        self._aa(ctx, r, call, pan)

        r.metrics["checks_answered"] = done
        reds = sum(1 for f in r.findings if f.severity in (S.RED, S.CRITICAL))
        r.summary = f"{len(done)} source checks answered by {src.name}; {reds} serious issue(s)."
        return r

    # --- individual checks -------------------------------------------------
    def _pan(self, r, res, entity, person):
        if not res:
            return
        if res.get("status") != "valid":
            r.findings.append(self.finding("VER_PAN_INVALID", S.CRITICAL, "PAN not valid at source", f"Status: {res.get('status')}"))
        elif not (names_match(res.get("name_on_record"), entity) or names_match(res.get("name_on_record"), person)):
            r.findings.append(self.finding("VER_PAN_NAME_MISMATCH", S.RED, "PAN belongs to a different name",
                                           f"Income Tax records: '{res.get('name_on_record')}', application: '{entity}'."))
        else:
            r.findings.append(self.finding("VER_PAN_OK", S.GREEN, "PAN verified with source", f"Name on record: {res.get('name_on_record')}"))

    def _gst(self, r, res, entity, person):
        if not res:
            return
        status = str(res.get("status", ""))
        if status.lower() != "active":
            r.findings.append(self.finding("VER_GST_INACTIVE", S.CRITICAL, f"GST registration is {status} at source"))
            return
        legal = res.get("legal_name")
        if legal and not (names_match(legal, entity) or names_match(legal, person) or names_match(res.get("trade_name"), entity)):
            r.findings.append(self.finding("VER_GST_NAME_MISMATCH", S.RED, "GSTIN registered to a different name", f"GST records: '{legal}'."))
        filings = [f for f in res.get("filings") or [] if f.get("return_type", "GSTR-3B") == "GSTR-3B"]
        missed = [f["period"] for f in filings if f.get("status") == "not_filed"]
        late = [f["period"] for f in filings if num(f.get("delay_days")) > 30]
        if len(missed) >= 3:
            r.findings.append(self.finding("VER_GST_NOT_FILED", S.RED, f"{len(missed)} GSTR-3B returns not filed in 12 months", ", ".join(missed)))
        elif missed or late:
            r.findings.append(self.finding("VER_GST_FILING_GAPS", S.AMBER, "Gaps in GST filing",
                                           (f"Not filed: {', '.join(missed)}. " if missed else "") + (f"Filed 30+ days late: {', '.join(late)}." if late else "")))
        elif filings:
            r.findings.append(self.finding("VER_GST_OK", S.GREEN, f"GST active; {len(filings)}/{len(filings)} returns filed on time"))

    def _mca(self, ctx, r, res):
        if not res:
            return
        status = str(res.get("status", ""))
        if status.lower() != "active":
            r.findings.append(self.finding("VER_MCA_INACTIVE", S.CRITICAL, f"Company status at MCA: {status}"))
            return
        ctx.facts["mca"] = res
        r.findings.append(self.finding("VER_MCA_ACTIVE", S.GREEN, "Company active at MCA", f"{res.get('cin')}, incorporated {res.get('incorporation_date')}"))
        disq = [d for d in res.get("directors") or [] if d.get("disqualified")]
        ctx.facts["disqualified_names"] = {str(d.get("name", "")).title() for d in disq}
        bad = [f"{d.get('name')} (DIN {d.get('din')})" for d in disq]
        if bad:
            r.findings.append(self.finding("VER_DIRECTOR_DISQUALIFIED", S.RED, "Disqualified director on the board", ", ".join(bad)))
        agm = to_date(res.get("last_agm_date"))
        if agm and (ctx.today - agm).days > 548:
            r.findings.append(self.finding("VER_MCA_FILINGS_OLD", S.AMBER, "Annual MCA filings look overdue", f"Last AGM {agm.isoformat()}."))
        lenders = {str(x.get("lender", "")).lower().split()[0] for b in ctx.all(D.BUREAU_REPORT) for x in b.fields.get("accounts") or [] if x.get("lender")}
        hidden = [f"{c.get('holder')} {inr(num(c.get('amount')))}" for c in res.get("charges") or []
                  if c.get("status") == "open" and str(c.get("holder", "")).lower().split()[0] not in lenders]
        if hidden and lenders:
            r.findings.append(self.finding("VER_CHARGE_NOT_IN_BUREAU", S.AMBER, "Open charge at MCA not seen on bureau report",
                                           "; ".join(hidden) + ". Possible secured debt not disclosed."))

    def _penny(self, r, call, src, account, ifsc, entity, person):
        if not account or not ifsc:
            r.missing_docs.append("Repayment bank account number and IFSC (for penny-drop check and NACH)")
            return
        res = call("Bank account (penny drop)", src.penny_drop, str(account), str(ifsc), entity or person)
        if not res:
            return
        masked = "XXXX" + str(account)[-4:]
        if not res.get("account_exists"):
            r.findings.append(self.finding("VER_ACCOUNT_INVALID", S.RED, f"Bank account {masked} does not exist or is closed"))
        elif not (names_match(res.get("name_at_bank"), entity) or names_match(res.get("name_at_bank"), person)):
            r.findings.append(self.finding("VER_ACCOUNT_NAME_MISMATCH", S.RED, f"Account {masked} is in another name", f"Bank says: '{res.get('name_at_bank')}'."))
        else:
            r.findings.append(self.finding("VER_ACCOUNT_OK", S.GREEN, f"Repayment account {masked} verified (penny drop)", f"{res.get('bank', '')}: {res.get('name_at_bank')}"))

    def _courts(self, r, res):
        if res is None:
            return
        cases = res.get("cases") or []
        serious, pending, disposed = [], [], []
        for c in cases:
            text = f"{c.get('nature', '')} {c.get('case_type', '')}".lower()
            line = f"{c.get('nature')} — {c.get('court')} {c.get('case_no')} ({c.get('party_role')}, {c.get('status')}, vs {c.get('counterparty')})"
            if c.get("status") == "pending" and c.get("party_role") in ("respondent", "accused") and any(w in text for w in SERIOUS_CASE_WORDS):
                serious.append(line)
            elif c.get("status") == "pending":
                pending.append(line)
            else:
                disposed.append(line)
        if serious:
            r.findings.append(self.finding("VER_COURT_SERIOUS", S.RED, "Pending case against the borrower (money-related)", "; ".join(serious)))
        if pending:
            r.findings.append(self.finding("VER_COURT_PENDING", S.AMBER, f"{len(pending)} other pending court case(s)", "; ".join(pending)))
        if not serious and not pending:
            r.findings.append(self.finding("VER_COURT_CLEAN", S.GREEN, "No pending court cases found",
                                           ("Disposed: " + "; ".join(disposed)) if disposed else ""))

    def _bureau(self, ctx, r, call, pan, entity):
        consent = ctx.f(D.LOAN_APPLICATION, "bureau_consent_ref")
        if not pan:
            return
        if not consent:
            r.findings.append(self.finding("VER_NO_CONSENT_BUREAU", S.AMBER, "No borrower consent on file for a live bureau pull",
                                           "Relying on the uploaded bureau copy, which can be edited."))
            r.missing_docs.append("Borrower's signed consent for EFL to pull the bureau report")
            return
        res = call("Bureau pull", ctx.sources.bureau_pull, pan, entity, str(consent), "CIBIL")
        if not res:
            return
        live = Document(filename=f"[live] {res.get('bureau', 'Bureau')} pull {res.get('report_date', '')}", doc_type=D.BUREAU_REPORT,
                        fields=res, read_by=f"bureau API: {ctx.sources.name}")
        uploaded = [d for d in ctx.all(D.BUREAU_REPORT) if str(d.fields.get("pan", pan)).upper() == pan]
        problems = []
        for up in uploaded:
            us, ls = num(up.fields.get("score"), -1), num(res.get("score"), -1)
            if us >= 0 and ls >= 0 and abs(us - ls) >= 10:
                problems.append(f"score {us:.0f} on the upload vs {ls:.0f} live")
            up_lenders = {str(x.get("lender", "")).lower() for x in up.fields.get("accounts") or []}
            for acc in res.get("accounts") or []:
                if acc.get("status") != "closed" and str(acc.get("lender", "")).lower() not in up_lenders:
                    problems.append(f"{acc.get('lender')} {acc.get('type')} ({acc.get('status')}, EMI {inr(num(acc.get('emi')))}) missing from the upload")
            up.superseded_by = live.filename
        ctx.docs.append(live)
        if problems:
            r.findings.append(self.finding("VER_BUREAU_TAMPERED", S.CRITICAL, "Uploaded bureau report doesn't match the live pull",
                                           "; ".join(problems) + ". The live report is used for the assessment."))
        else:
            r.findings.append(self.finding("VER_BUREAU_LIVE", S.GREEN, "Bureau pulled live" + (" and matches the uploaded copy" if uploaded else ""),
                                           f"Score {res.get('score')}, report date {res.get('report_date')}."))

    def _aa(self, ctx, r, call, pan):
        handle = ctx.f(D.LOAN_APPLICATION, "aa_consent_handle")
        if not pan:
            return
        if not handle:
            r.findings.append(self.finding("VER_NO_CONSENT_AA", S.AMBER, "No Account Aggregator consent; using the uploaded statement",
                                           "Uploaded PDFs can be edited. Ask the borrower to approve sharing via their AA app."))
            r.missing_docs.append("Account Aggregator consent from the borrower (bank statement direct from the bank)")
            return
        res = call("Account Aggregator", ctx.sources.aa_fetch, pan, str(handle), 12)
        if not res or not res.get("transactions"):
            return
        live = Document(filename=f"[live] Account Aggregator: {res.get('bank', '')} XX{res.get('account_last4', '')}", doc_type=D.BANK_STATEMENT,
                        fields=res, read_by=f"Account Aggregator: {ctx.sources.name}")
        live_m = _credits_by_month(res["transactions"])
        problems = []
        for up in ctx.all(D.BANK_STATEMENT):
            up_m = _credits_by_month(up.fields.get("transactions") or [])
            overlap = sorted(set(up_m) & set(live_m))
            if overlap:
                u, l = sum(up_m[k] for k in overlap), sum(live_m[k] for k in overlap)
                if l and abs(u - l) / l > 0.05:
                    problems.append(f"'{up.filename}' shows credits of {inr(u)} for {len(overlap)} months; the bank's own data shows {inr(l)} ({(u - l) / l:+.0%})")
            up.superseded_by = live.filename
        ctx.docs.append(live)
        if problems:
            r.findings.append(self.finding("VER_STATEMENT_TAMPERED", S.CRITICAL, "Uploaded bank statement doesn't match the bank's data",
                                           "; ".join(problems) + ". The Account Aggregator data is used for the assessment."))
        else:
            r.findings.append(self.finding("VER_STATEMENT_LIVE", S.GREEN, f"Bank statement fetched via Account Aggregator ({len(live_m)} months)",
                                           "Matches the uploaded statement." if any(d.superseded_by == live.filename for d in ctx.docs) else ""))


def _credits_by_month(txns) -> dict:
    out: dict = defaultdict(float)
    for t in txns:
        d = to_date(t.get("date"))
        if d:
            out[(d.year, d.month)] += num(t.get("credit"))
    return out
