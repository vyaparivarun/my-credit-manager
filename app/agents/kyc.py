"""KYC & Identity agent: IDs valid, consistent across documents, business vintage."""
from __future__ import annotations

from ..models import AgentReport, DocType as D, Severity as S
from .base import Agent, Context, names_match, to_date


class KycAgent(Agent):
    name = "kyc"
    title = "KYC & identity"

    def run(self, ctx: Context) -> AgentReport:
        r = AgentReport(agent=self.name)
        v = ctx.verifier

        app_pan = str(ctx.f(D.LOAN_APPLICATION, "pan") or ctx.f(D.PAN_CARD, "pan") or "").upper()
        card_pan = str(ctx.f(D.PAN_CARD, "pan") or "").upper()
        gstin = str(ctx.f(D.GST_CERTIFICATE, "gstin") or ctx.f(D.LOAN_APPLICATION, "gstin") or "").upper()
        entity = ctx.f(D.LOAN_APPLICATION, "entity_name") or ctx.f(D.GST_CERTIFICATE, "legal_name") or ctx.f(D.PAN_CARD, "name")
        r.metrics["entity_name"] = entity

        # PAN
        if app_pan:
            pv = v.verify_pan(app_pan, entity)
            r.metrics["pan_check"] = pv
            if not pv["format_ok"]:
                r.findings.append(self.finding("KYC_PAN_INVALID", S.RED, "PAN format invalid", f"'{app_pan}' is not a valid PAN.", ["loan_application.pan"]))
            else:
                constitution = str(ctx.f(D.LOAN_APPLICATION, "constitution") or "").lower()
                expected = {"proprietorship": "individual", "partnership": "firm/LLP", "llp": "firm/LLP", "pvt_ltd": "company", "public_ltd": "company"}.get(constitution)
                if expected and pv["holder_type"] != expected:
                    r.findings.append(self.finding("KYC_PAN_TYPE_MISMATCH", S.AMBER, "PAN type doesn't match constitution",
                                                   f"PAN is for a {pv['holder_type']}, application says {constitution}.", ["pan_card.pan", "loan_application.constitution"]))
        if card_pan and app_pan and card_pan != app_pan:
            r.findings.append(self.finding("KYC_NAME_MISMATCH", S.RED, "PAN on card differs from application", f"{card_pan} vs {app_pan}", ["pan_card.pan", "loan_application.pan"]))

        # GSTIN
        if gstin:
            gv = v.verify_gstin(gstin)
            r.metrics["gstin_check"] = gv
            if not gv["format_ok"]:
                r.findings.append(self.finding("KYC_GSTIN_INVALID", S.RED, "GSTIN fails format/checksum", f"'{gstin}' is not a valid GSTIN.", ["gst_certificate.gstin"]))
            elif app_pan and gv["embedded_pan"] != app_pan:
                r.findings.append(self.finding("KYC_GSTIN_PAN_MISMATCH", S.RED, "GSTIN belongs to a different PAN",
                                               f"GSTIN carries PAN {gv['embedded_pan']}, entity PAN is {app_pan}.", ["gst_certificate.gstin", "loan_application.pan"]))
            else:
                r.findings.append(self.finding("KYC_GSTIN_OK", S.GREEN, "GSTIN valid and matches entity PAN", f"State: {gv.get('state') or 'n/a'}"))
            site_state = ctx.f(D.SOLAR_QUOTATION, "site_state") or ctx.f(D.LOAN_APPLICATION, "site_state")
            if gv.get("state") and site_state and gv["state"].lower() != str(site_state).lower():
                r.findings.append(self.finding("KYC_STATE_DIFFERENT", S.INFO, "Site is in a different state from GST registration",
                                               f"GST: {gv['state']}, site: {site_state}. Check for an additional place of business."))

        status = str(ctx.f(D.GST_CERTIFICATE, "status") or "").lower()
        if status and status != "active":
            r.findings.append(self.finding("KYC_GST_INACTIVE", S.CRITICAL, "GST registration not active", f"Status: {status}", ["gst_certificate.status"]))

        udyam = ctx.f(D.UDYAM, "udyam_number")
        if udyam and not v.verify_udyam(udyam)["format_ok"]:
            r.findings.append(self.finding("KYC_UDYAM_INVALID", S.AMBER, "Udyam number format invalid", str(udyam), ["udyam.udyam_number"]))

        # Name consistency across documents
        sources = {
            "PAN card": ctx.f(D.PAN_CARD, "name"),
            "GST certificate": ctx.f(D.GST_CERTIFICATE, "legal_name"),
            "bank statement": ctx.f(D.BANK_STATEMENT, "account_holder"),
            "bureau report": ctx.f(D.BUREAU_REPORT, "name"),
            "financials": ctx.f(D.FINANCIALS, "entity_name"),
        }
        trade = ctx.f(D.GST_CERTIFICATE, "trade_name")
        # For proprietorships, PAN / GST legal name / bureau are in the proprietor's own name.
        person = ctx.f(D.LOAN_APPLICATION, "applicant_name")
        accepted = [entity, trade, person]
        mismatches = [f"{k}: '{val}'" for k, val in sources.items() if val and not any(names_match(a, val) for a in accepted if a)]
        if mismatches:
            r.findings.append(self.finding("KYC_NAME_MISMATCH", S.RED, "Borrower name differs across documents",
                                           f"Application: '{entity}'. Differs on " + "; ".join(mismatches)))
        elif entity:
            r.findings.append(self.finding("KYC_NAMES_CONSISTENT", S.GREEN, "Borrower name consistent across documents"))

        # Vintage
        reg = to_date(ctx.f(D.GST_CERTIFICATE, "registration_date")) or to_date(ctx.f(D.UDYAM, "incorporation_date")) or to_date(ctx.f(D.PAN_CARD, "dob_or_incorporation"))
        if reg:
            years = (ctx.today - reg).days / 365.25
            r.metrics["vintage_years"] = round(years, 1)
            if years < ctx.t("financials", "min_vintage_years"):
                r.findings.append(self.finding("KYC_VINTAGE_LOW", S.RED, "Business vintage below policy",
                                               f"{years:.1f} years since {reg.isoformat()}; policy needs {ctx.t('financials', 'min_vintage_years')}."))
            else:
                r.findings.append(self.finding("KYC_VINTAGE_OK", S.GREEN, f"Business running {years:.1f} years"))

        if (app_pan or gstin) and ctx.sources is None:
            r.findings.append(self.finding("KYC_NOT_SOURCE_VERIFIED", S.AMBER, "IDs checked for format only",
                                           "PAN/GSTIN/Udyam have not been confirmed with the issuing source. Connect verification APIs."))

        reds = sum(1 for x in r.findings if x.severity in (S.RED, S.CRITICAL))
        r.summary = f"{entity or 'Borrower'}: {'identity issues found' if reds else 'identity consistent'} ({reds} serious)."
        return r
