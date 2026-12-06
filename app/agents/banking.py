"""Banking agent: reads the bank statement like a credit officer would."""
from __future__ import annotations

from collections import defaultdict

from ..models import AgentReport, DocType as D, Severity as S
from .base import Agent, Context, inr, num, to_date

BOUNCE_WORDS = ("return", "bounce", "insufficient", "rtn", "dishonour", "unpaid")
EMI_WORDS = ("emi", "nach", "ach d", "ach-d", "loan", "ecs")
CASH_WORDS = ("cash dep", "by cash", "cash deposit", "cdm")


class BankingAgent(Agent):
    name = "banking"
    title = "Bank statement"

    def run(self, ctx: Context) -> AgentReport:
        r = AgentReport(agent=self.name)
        stmts = ctx.all(D.BANK_STATEMENT)
        txns = [t for b in stmts for t in (b.fields.get("transactions") or [])]
        if not txns:
            r.summary = "No bank statement transactions to analyse."
            return r

        dated = [(to_date(t.get("date")), t) for t in txns]
        dated = [(d, t) for d, t in dated if d]
        dated.sort(key=lambda x: x[0])
        start, end = dated[0][0], dated[-1][0]
        months = sorted({(d.year, d.month) for d, _ in dated})
        n_months = len(months)

        credits = sum(num(t.get("credit")) for _, t in dated)
        avg_monthly_credit = credits / max(1, n_months)
        balances = [num(t.get("balance")) for _, t in dated if t.get("balance") not in (None, "")]
        avg_bal = sum(balances) / len(balances) if balances else 0.0

        # month-end balances are a better proxy than per-transaction averages
        month_end: dict[tuple, float] = {}
        for d, t in dated:
            if t.get("balance") not in (None, ""):
                month_end[(d.year, d.month)] = num(t.get("balance"))
        avg_month_end = sum(month_end.values()) / len(month_end) if month_end else avg_bal

        six_mo_cut = (end.year * 12 + end.month) - 6
        bounces = [t for d, t in dated if any(w in str(t.get("narration", "")).lower() for w in BOUNCE_WORDS)
                   and (d.year * 12 + d.month) > six_mo_cut]
        cash = sum(num(t.get("credit")) for _, t in dated if any(w in str(t.get("narration", "")).lower() for w in CASH_WORDS))

        emi_by_month: dict[tuple, float] = defaultdict(float)
        for d, t in dated:
            nar = str(t.get("narration", "")).lower()
            if num(t.get("debit")) > 0 and any(w in nar for w in EMI_WORDS) and not any(w in nar for w in BOUNCE_WORDS):
                emi_by_month[(d.year, d.month)] += num(t.get("debit"))
        recent = sorted(emi_by_month)[-3:]
        observed_emi = sum(emi_by_month[m] for m in recent) / len(recent) if recent else 0.0

        r.metrics.update({
            "period": f"{start.isoformat()} to {end.isoformat()}", "months_covered": n_months,
            "total_credits": round(credits), "avg_monthly_credit": round(avg_monthly_credit),
            "avg_month_end_balance": round(avg_month_end), "bounces_6m": len(bounces),
            "cash_deposit_share": round(cash / credits, 2) if credits else 0, "observed_emi_monthly": round(observed_emi),
        })

        need = ctx.t("banking", "months_required")
        if n_months < need:
            r.findings.append(self.finding("BNK_PERIOD_SHORT", S.AMBER, f"Statement covers {n_months} of {need} months"))
            r.missing_docs.append(f"Bank statement for the full {need} months (Account Aggregator preferred)")

        if len(bounces) > ctx.t("banking", "max_bounces_6m"):
            r.findings.append(self.finding("BNK_BOUNCES", S.RED, f"{len(bounces)} bounces/returns in last 6 months",
                                           "; ".join(f"{t.get('date')} {t.get('narration')}" for t in bounces[:4])))
        elif bounces:
            r.findings.append(self.finding("BNK_BOUNCES_FEW", S.AMBER, f"{len(bounces)} bounce(s) in last 6 months",
                                           "; ".join(f"{t.get('date')} {t.get('narration')}" for t in bounces)))
        else:
            r.findings.append(self.finding("BNK_NO_BOUNCES", S.GREEN, "No bounces in last 6 months"))

        if credits and cash / credits > ctx.t("banking", "max_cash_deposit_share"):
            r.findings.append(self.finding("BNK_CASH_HEAVY", S.AMBER, f"Cash deposits are {cash / credits:.0%} of credits"))

        bureau_emi = ctx.facts.get("existing_emi_monthly", 0.0)
        tol = ctx.t("banking", "undisclosed_emi_tolerance")
        if observed_emi > bureau_emi * (1 + tol) + 1000:
            r.findings.append(self.finding("BNK_UNDISCLOSED_EMI", S.RED, "Bank shows more EMIs than the bureau report",
                                           f"Observed {inr(observed_emi)}/month vs bureau {inr(bureau_emi)}/month. Possible undisclosed or informal loans."))
        ctx.facts["observed_emi_monthly"] = observed_emi

        new_emi = ctx.facts.get("new_emi_monthly", 0.0)
        if new_emi:
            ratio = avg_month_end / new_emi
            r.metrics["balance_to_new_emi"] = round(ratio, 2)
            if ratio < ctx.t("banking", "min_avg_balance_to_emi"):
                r.findings.append(self.finding("BNK_LOW_BALANCE", S.AMBER, f"Average balance is {ratio:.1f}× the new EMI",
                                               f"Avg month-end balance {inr(avg_month_end)} vs EMI {inr(new_emi)}."))
            else:
                r.findings.append(self.finding("BNK_BALANCE_OK", S.GREEN, f"Average balance {ratio:.1f}× the new EMI"))

        # Window dressing: a big credit in the last 15 days
        mult = ctx.t("banking", "window_dressing_multiple")
        late = [(d, t) for d, t in dated if (end - d).days <= 15 and num(t.get("credit")) > mult * avg_monthly_credit]
        if late:
            d, t = late[0]
            r.findings.append(self.finding("BNK_WINDOW_DRESSING", S.RED, "Unusually large credit just before statement end",
                                           f"{d.isoformat()} {t.get('narration')} {inr(num(t.get('credit')))} vs avg monthly credit {inr(avg_monthly_credit)}."))

        # GST turnover vs bank credits
        gst_annual = None
        gr = ctx.first(D.GST_RETURNS)
        if gr and gr.fields.get("months"):
            vals = [num(m.get("taxable_turnover")) for m in gr.fields["months"]]
            gst_annual = sum(vals) / len(vals) * 12
        else:
            years = (ctx.first(D.FINANCIALS).fields.get("years") if ctx.first(D.FINANCIALS) else None) or []
            if years:
                gst_annual = num(sorted(years, key=lambda y: str(y.get("fy")))[-1].get("turnover"))
        if gst_annual:
            bank_annual = avg_monthly_credit * 12
            diff = (bank_annual - gst_annual) / gst_annual
            r.metrics.update({"declared_turnover_annual": round(gst_annual), "bank_credits_annualised": round(bank_annual)})
            if abs(diff) > ctx.t("banking", "gst_vs_bank_tolerance"):
                r.findings.append(self.finding("BNK_GST_MISMATCH", S.AMBER, f"Bank credits {diff:+.0%} vs declared turnover",
                                               f"Bank ≈ {inr(bank_annual)}/yr vs declared {inr(gst_annual)}/yr."))
            else:
                r.findings.append(self.finding("BNK_GST_RECONCILES", S.GREEN, "Bank credits reconcile with declared turnover", f"{diff:+.0%}"))

        r.summary = (f"{n_months} months, avg credits {inr(avg_monthly_credit)}/month, avg balance {inr(avg_month_end)}, "
                     f"{len(bounces)} bounce(s) in 6 months.")
        return r
