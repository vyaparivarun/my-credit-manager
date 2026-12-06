"""Bureau agent: score, DPD history, derogatory statuses, enquiries, existing EMIs."""
from __future__ import annotations

from ..models import AgentReport, DocType as D, Severity as S
from .base import Agent, Context, inr, num, to_date

DEROG = {"written_off", "settled", "suit_filed", "wilful_default", "restructured"}


class BureauAgent(Agent):
    name = "bureau"
    title = "Bureau (CIBIL / CRIF / Experian)"

    def run(self, ctx: Context) -> AgentReport:
        r = AgentReport(agent=self.name)
        reports = ctx.all(D.BUREAU_REPORT)
        if not reports:
            r.summary = "No bureau report on file."
            ctx.facts["existing_emi_monthly"] = 0.0
            return r

        total_emi = 0.0
        min_score = None
        for rep in reports:
            f = rep.fields
            who = f.get("name") or rep.filename
            score = f.get("score")
            if score not in (None, ""):
                s = int(num(score))
                min_score = s if min_score is None else min(min_score, s)
                if s < ctx.t("bureau", "hard_min_score"):
                    r.findings.append(self.finding("BUR_SCORE_LOW", S.CRITICAL, f"Score {s} below hard minimum", f"{who}", [rep.filename]))
                elif s < ctx.t("bureau", "min_score"):
                    r.findings.append(self.finding("BUR_SCORE_BELOW_MIN", S.RED, f"Score {s} below policy minimum {ctx.t('bureau', 'min_score')}", f"{who}", [rep.filename]))
                elif s >= ctx.t("bureau", "good_score"):
                    r.findings.append(self.finding("BUR_SCORE_GOOD", S.GREEN, f"Strong bureau score {s}", f"{who}", [rep.filename]))

            app_pan = str(ctx.f(D.LOAN_APPLICATION, "pan") or "").upper()
            rep_pan = str(f.get("pan") or "").upper()
            if app_pan and rep_pan and rep_pan != app_pan and len(reports) == 1:
                r.findings.append(self.finding("BUR_PAN_MISMATCH", S.RED, "Bureau report is for a different PAN", f"{rep_pan} vs application {app_pan}", [rep.filename]))

            rd = to_date(f.get("report_date"))
            if rd and (ctx.today - rd).days > ctx.t("bureau", "max_report_age_days"):
                r.findings.append(self.finding("BUR_STALE", S.AMBER, "Bureau report is old", f"Pulled {rd.isoformat()} ({(ctx.today - rd).days} days ago)", [rep.filename]))

            enq = int(num(f.get("enquiries_6m")))
            if enq > ctx.t("bureau", "max_enquiries_6m"):
                r.findings.append(self.finding("BUR_ENQUIRIES_HIGH", S.AMBER, f"{enq} credit enquiries in 6 months", "Borrower may be shopping for credit or been declined elsewhere.", [rep.filename]))

            worst12, worst_ever, derogs, active = 0, 0, [], 0
            for a in f.get("accounts") or []:
                status = str(a.get("status") or "").lower()
                if status in DEROG:
                    derogs.append(f"{a.get('lender')} {a.get('type')} ({status})")
                worst12 = max(worst12, int(num(a.get("max_dpd_12m"))))
                worst_ever = max(worst_ever, int(num(a.get("max_dpd_ever"))))
                if status == "active":
                    active += 1
                    if not a.get("guarantor"):
                        total_emi += num(a.get("emi"))
            if derogs:
                r.findings.append(self.finding("BUR_DEROG", S.CRITICAL, "Derogatory account status", "; ".join(derogs), [rep.filename]))
            if worst_ever >= 90:
                r.findings.append(self.finding("BUR_DPD90", S.CRITICAL, f"{worst_ever}+ DPD in history", who, [rep.filename]))
            if worst12 > 30:
                r.findings.append(self.finding("BUR_DPD_12M", S.RED, f"{worst12} DPD in last 12 months", who, [rep.filename]))
            elif worst12 > 0:
                r.findings.append(self.finding("BUR_DPD_MINOR", S.AMBER, f"Up to {worst12} DPD in last 12 months", who, [rep.filename]))
            elif not derogs and worst_ever == 0:
                r.findings.append(self.finding("BUR_CLEAN", S.GREEN, "Clean repayment track (no DPD)", f"{who}: {active} active accounts", [rep.filename]))

        ctx.facts["existing_emi_monthly"] = total_emi
        r.metrics.update({"min_score": min_score, "existing_emi_monthly": round(total_emi), "reports": len(reports)})
        r.summary = f"Lowest score {min_score}; existing EMIs {inr(total_emi)}/month."
        return r
