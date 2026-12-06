"""Financials agent: profitability, trend, leverage and DSCR including the new solar EMI."""
from __future__ import annotations

from ..models import AgentReport, DocType as D, Severity as S
from .base import Agent, Context, inr, num


class FinancialsAgent(Agent):
    name = "financials"
    title = "Financials & repayment capacity"

    def run(self, ctx: Context) -> AgentReport:
        r = AgentReport(agent=self.name)
        fin = ctx.first(D.FINANCIALS)
        years = sorted((fin.fields.get("years") or []) if fin else [], key=lambda y: str(y.get("fy")))
        need = ctx.t("financials", "years_required")
        if 0 < len(years) < need:   # none on file is already requested by the document checklist
            r.missing_docs.append(f"ITR / audited financials for the last {need} years ({len(years)} on file)")
        if not years:
            r.summary = "No financials on file; DSCR not computed."
            return r

        latest = years[-1]
        np_ = num(latest.get("net_profit"))
        dep = num(latest.get("depreciation"))
        intr = num(latest.get("interest"))
        turnover = num(latest.get("turnover"))
        debt = num(latest.get("total_debt"))
        nw = num(latest.get("net_worth"))
        r.metrics.update({"latest_fy": latest.get("fy"), "turnover": round(turnover), "net_profit": round(np_),
                          "net_margin": round(np_ / turnover, 3) if turnover else None})

        if np_ < 0:
            r.findings.append(self.finding("FIN_LOSS", S.RED, f"Net loss {inr(np_)} in {latest.get('fy')}"))
        elif turnover and np_ / turnover > 0:
            r.findings.append(self.finding("FIN_PROFITABLE", S.GREEN, f"Profitable: {np_ / turnover:.1%} net margin in {latest.get('fy')}"))

        if len(years) >= 2:
            prev = num(years[-2].get("turnover"))
            if prev:
                g = turnover / prev - 1
                r.metrics["turnover_growth"] = round(g, 3)
                if g < -ctx.t("financials", "max_turnover_drop"):
                    r.findings.append(self.finding("FIN_TURNOVER_DROP", S.AMBER, f"Turnover fell {abs(g):.0%} year on year"))
                elif g > 0:
                    r.findings.append(self.finding("FIN_GROWTH", S.GREEN, f"Turnover grew {g:.0%} year on year"))

        if nw > 0 and debt:
            lev = debt / nw
            r.metrics["debt_to_networth"] = round(lev, 2)
            if lev > ctx.t("financials", "max_debt_to_networth"):
                r.findings.append(self.finding("FIN_LEVERAGE_HIGH", S.AMBER, f"Debt is {lev:.1f}× net worth"))
        elif nw <= 0 and "net_worth" in latest:
            r.findings.append(self.finding("FIN_LEVERAGE_HIGH", S.AMBER, "Net worth is zero or negative"))

        # DSCR = cash available for debt service / all annual EMIs (existing + new)
        savings = ctx.facts.get("annual_solar_savings", 0.0) * ctx.t("solar", "savings_credit_factor")
        existing = max(ctx.facts.get("existing_emi_monthly", 0.0), ctx.facts.get("observed_emi_monthly", 0.0)) * 12
        new = ctx.facts.get("new_emi_monthly", 0.0) * 12
        cash_avail = np_ + dep + intr + savings
        service = existing + new
        if service > 0:
            dscr = cash_avail / service
            ctx.facts["dscr"] = dscr
            r.metrics.update({"dscr": round(dscr, 2), "cash_available": round(cash_avail), "annual_debt_service": round(service),
                              "solar_savings_counted": round(savings)})
            detail = (f"(PAT {inr(np_)} + dep {inr(dep)} + interest {inr(intr)} + {ctx.t('solar', 'savings_credit_factor'):.0%} of solar savings {inr(savings)}) "
                      f"÷ (existing EMIs {inr(existing)} + new EMI {inr(new)}) per year")
            if dscr < ctx.t("financials", "hard_min_dscr"):
                r.findings.append(self.finding("FIN_DSCR_CRITICAL", S.CRITICAL, f"DSCR {dscr:.2f} below hard minimum", detail))
            elif dscr < ctx.t("financials", "min_dscr"):
                r.findings.append(self.finding("FIN_DSCR_LOW", S.RED, f"DSCR {dscr:.2f} below policy {ctx.t('financials', 'min_dscr')}", detail))
            else:
                r.findings.append(self.finding("FIN_DSCR_OK", S.GREEN, f"DSCR {dscr:.2f} meets policy", detail))

        r.summary = f"{latest.get('fy')}: turnover {inr(turnover)}, PAT {inr(np_)}, DSCR {r.metrics.get('dscr', 'n/a')}."
        return r
