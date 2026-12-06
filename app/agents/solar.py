"""Solar asset agent: fair price, BOM, sizing vs consumption, savings, roof rights,
borrower's real contribution (the "20% that never existed" check)."""
from __future__ import annotations

from datetime import timedelta

from ..models import AgentReport, DocType as D, Severity as S
from ..verifiers import gstin_checksum_ok
from .base import Agent, Context, emi, inr, names_match, num, to_date


class SolarAgent(Agent):
    name = "solar"
    title = "Solar asset, price & contribution"

    def run(self, ctx: Context) -> AgentReport:
        r = AgentReport(agent=self.name)
        T = lambda k: ctx.t("solar", k)  # noqa: E731
        L = lambda k: ctx.t("loan", k)  # noqa: E731

        q = ctx.first(D.SOLAR_QUOTATION)
        app = ctx.first(D.LOAN_APPLICATION)
        amount = num(ctx.f(D.LOAN_APPLICATION, "loan_amount"))
        rate = num(ctx.f(D.LOAN_APPLICATION, "interest_rate"), 12.0)
        tenure = int(num(ctx.f(D.LOAN_APPLICATION, "tenure_months"), 60))
        new_emi = emi(amount, rate, tenure)
        ctx.facts.update({"requested_amount": amount, "new_emi_monthly": new_emi, "tenure_months": tenure, "rate": rate})
        r.metrics.update({"requested_amount": amount, "tenure_months": tenure, "rate_pct": rate, "new_emi_monthly": round(new_emi)})

        if tenure > L("max_tenure_months"):
            r.findings.append(self.finding("LON_TENURE_HIGH", S.RED, f"Tenure {tenure} months above policy max {L('max_tenure_months')}"))
        if amount and not (L("min_amount") <= amount <= L("max_amount")):
            r.findings.append(self.finding("LON_AMOUNT_OUT_OF_RANGE", S.RED, f"Loan amount {inr(amount)} outside product range"))

        if not q:
            r.summary = "No EPC quotation on file; asset checks skipped."
            return r

        qf = q.fields
        cap = num(qf.get("capacity_kw")) or num(ctx.f(D.LOAN_APPLICATION, "capacity_kw"))
        total = num(qf.get("total_amount"))
        site_state = qf.get("site_state") or ctx.f(D.LOAN_APPLICATION, "site_state") or "default"

        # Capacity / cost consistency with the application
        app_cap = num(ctx.f(D.LOAN_APPLICATION, "capacity_kw"))
        if app and app_cap and cap and abs(app_cap - cap) / cap > 0.02:
            r.findings.append(self.finding("SOL_CAPACITY_MISMATCH", S.RED, "Capacity differs: application vs quote", f"{app_cap} kW vs {cap} kW"))
        app_cost = num(ctx.f(D.LOAN_APPLICATION, "project_cost"))
        if app and app_cost and total and abs(app_cost - total) / total > 0.02:
            r.findings.append(self.finding("SOL_COST_MISMATCH", S.RED, "Project cost differs: application vs quote", f"{inr(app_cost)} vs {inr(total)}"))

        # Price per kW vs fair band
        fair_cost = total
        if cap and total:
            ppk = total / cap
            r.metrics["price_per_kw"] = round(ppk)
            lo, hi, tol = T("price_per_kw_min"), T("price_per_kw_max"), T("price_padding_tolerance")
            fair_cost = min(total, cap * hi)
            if ppk > hi * (1 + tol):
                r.findings.append(self.finding("SOL_PRICE_PADDED", S.RED, f"Quote {inr(ppk)}/kW is far above fair band",
                                               f"Fair band {inr(lo)}–{inr(hi)}/kW. Invoice may be padded to hide the borrower's contribution. Fair cost {inr(fair_cost)} vs quote {inr(total)}.",
                                               [q.filename]))
            elif ppk > hi:
                r.findings.append(self.finding("SOL_PRICE_HIGH", S.AMBER, f"Quote {inr(ppk)}/kW above fair band", f"Fair band {inr(lo)}–{inr(hi)}/kW.", [q.filename]))
            elif ppk < lo:
                r.findings.append(self.finding("SOL_PRICE_LOW", S.AMBER, f"Quote {inr(ppk)}/kW below fair band", "Check component quality and makes.", [q.filename]))
            else:
                r.findings.append(self.finding("SOL_PRICE_FAIR", S.GREEN, f"Price {inr(ppk)}/kW within fair band", f"{inr(lo)}–{inr(hi)}/kW", [q.filename]))
        r.metrics["fair_cost"] = round(fair_cost)
        ctx.facts["fair_cost"] = fair_cost

        # BOM
        lines = qf.get("line_items") or []
        if len(lines) < T("min_bom_lines"):
            r.findings.append(self.finding("SOL_BOM_NOT_ITEMISED", S.AMBER, "Quote is not itemised", f"{len(lines)} line items; need makes, quantities and unit prices.", [q.filename]))
        else:
            s = sum(num(li.get("amount")) for li in lines)
            if total and abs(s - total) / total > T("bom_sum_tolerance"):
                r.findings.append(self.finding("SOL_BOM_SUM_MISMATCH", S.RED, "BOM lines don't add up to quote total", f"Lines total {inr(s)}, quote says {inr(total)}.", [q.filename]))
            else:
                r.findings.append(self.finding("SOL_BOM_OK", S.GREEN, f"Itemised BOM ({len(lines)} lines) reconciles to total", f"Modules: {qf.get('module_make', '?')}, inverter: {qf.get('inverter_make', '?')}", [q.filename]))

        epc_gstin = qf.get("epc_gstin")
        if epc_gstin and not gstin_checksum_ok(str(epc_gstin)):
            r.findings.append(self.finding("SOL_EPC_GSTIN_INVALID", S.AMBER, "EPC GSTIN invalid", str(epc_gstin), [q.filename]))

        # Sizing and savings
        yields = T("specific_yield_kwh_per_kw_year")
        sy = yields.get(site_state, yields["default"])
        gen = cap * sy
        bill = ctx.first(D.ELECTRICITY_BILL)
        annual_savings = 0.0
        if bill:
            months = bill.fields.get("monthly_units") or []
            units = [num(m.get("units")) for m in months]
            if units:
                annual_use = sum(units) / len(units) * 12
                tariff = num(bill.fields.get("avg_tariff_per_unit"), 8.0)
                ratio = gen / annual_use if annual_use else 0
                annual_savings = min(gen, annual_use) * tariff
                r.metrics.update({"annual_generation_kwh": round(gen), "annual_consumption_kwh": round(annual_use),
                                  "generation_to_consumption": round(ratio, 2), "tariff": tariff, "annual_savings": round(annual_savings)})
                if ratio > T("max_oversize_ratio"):
                    r.findings.append(self.finding("SOL_OVERSIZED", S.AMBER, f"System makes {ratio:.0%} of site consumption",
                                                   f"{cap} kW ≈ {gen:,.0f} kWh/yr vs use {annual_use:,.0f} kWh/yr. Excess may earn little under net-metering."))
                else:
                    r.findings.append(self.finding("SOL_SIZING_OK", S.GREEN, f"Sized to consumption ({ratio:.0%})"))
            load = num(bill.fields.get("sanctioned_load_kw"))
            if load and cap > load:
                r.findings.append(self.finding("SOL_LOAD_BELOW_CAPACITY", S.AMBER, f"Sanctioned load {load:g} kW below system {cap:g} kW", "Net-metering usually limited to sanctioned load."))
            owner = bill.fields.get("consumer_name")
            ent = ctx.f(D.LOAN_APPLICATION, "entity_name")
            if owner and ent and not names_match(owner, ent) and not names_match(owner, ctx.f(D.LOAN_APPLICATION, "applicant_name")):
                r.findings.append(self.finding("SOL_SITE_OWNER_DIFFERENT", S.AMBER, "Electricity connection in another name", f"Bill: '{owner}', borrower: '{ent}'."))
        ctx.facts["annual_solar_savings"] = annual_savings
        if annual_savings and new_emi:
            cover = annual_savings / (new_emi * 12)
            r.metrics["savings_to_emi"] = round(cover, 2)
            sev = S.GREEN if cover >= 1 else S.INFO
            r.findings.append(self.finding("SOL_SAVINGS_COVER", sev, f"Solar savings cover {cover:.0%} of the new EMI",
                                           f"Savings ≈ {inr(annual_savings / 12)}/month vs EMI {inr(new_emi)}."))

        # Roof rights
        prop = ctx.first(D.PROPERTY_PROOF)
        if prop:
            own = str(prop.fields.get("ownership") or "").lower()
            if own in ("leased", "rented"):
                yrs = num(prop.fields.get("lease_years_remaining"))
                if yrs * 12 < tenure:
                    r.findings.append(self.finding("SOL_LEASE_SHORT", S.RED, "Roof lease shorter than loan tenure", f"{yrs:g} years left vs {tenure} months.", [prop.filename]))
            owner = prop.fields.get("owner_name")
            ent = ctx.f(D.LOAN_APPLICATION, "entity_name")
            if own == "owned" and owner and ent and not names_match(owner, ent) and not names_match(owner, ctx.f(D.LOAN_APPLICATION, "applicant_name")):
                r.findings.append(self.finding("SOL_SITE_OWNER_DIFFERENT", S.AMBER, "Roof owned by someone else", f"Owner '{owner}'.", [prop.filename]))

        # Contribution and LTV on FAIR cost
        if fair_cost and amount:
            contribution = 1 - amount / fair_cost
            r.metrics["borrower_contribution_on_fair_cost"] = round(contribution, 3)
            max_loan = fair_cost * L("max_ltv")
            rec = min(amount, max_loan)
            ctx.facts["recommended_amount"] = rec
            r.metrics["recommended_amount"] = round(rec)
            if contribution < L("min_borrower_contribution") - 1e-9:
                sev_code = "SOL_LOW_CONTRIBUTION" if contribution < L("min_borrower_contribution") - 0.05 else "SOL_LTV_EXCEEDED"
                sev = S.RED if sev_code == "SOL_LOW_CONTRIBUTION" else S.AMBER
                title = ("Loan is more than the fair cost of the system (borrower has no real stake)" if contribution <= 0
                         else f"Borrower's real stake is {contribution:.0%} of fair cost")
                r.findings.append(self.finding(sev_code, sev, title,
                                               f"Policy needs {L('min_borrower_contribution'):.0%}. Max loan on fair cost {inr(max_loan)} vs requested {inr(amount)}."))
            else:
                r.findings.append(self.finding("SOL_CONTRIBUTION_OK", S.GREEN, f"Borrower stake {contribution:.0%} of fair cost"))

        # Margin money trail
        self._margin_trace(ctx, r, qf)

        r.summary = (f"{cap:g} kW at {inr(r.metrics.get('price_per_kw'))}/kW; fair cost {inr(fair_cost)}; "
                     f"recommended loan {inr(ctx.facts.get('recommended_amount'))}.")
        return r

    def _margin_trace(self, ctx: Context, r: AgentReport, qf: dict) -> None:
        receipt = ctx.first(D.MARGIN_RECEIPT)
        if not receipt:
            r.missing_docs.append("Proof the borrower's own contribution was paid to the EPC from the borrower's account (needed before disbursal)")
            return
        mf = receipt.fields
        amt = num(mf.get("amount"))
        mode = str(mf.get("mode") or "").lower()
        if mode == "cash":
            r.findings.append(self.finding("SOL_MARGIN_CASH", S.RED, "Borrower contribution paid in cash", f"{inr(amt)} in cash can't be traced.", [receipt.filename]))
            return
        paid_on = to_date(mf.get("date"))
        epc = qf.get("epc_name") or mf.get("payee_name") or ""
        epc_key = str(epc).split()[0].lower() if epc else ""
        txns = [t for b in ctx.all(D.BANK_STATEMENT) for t in (b.fields.get("transactions") or [])]
        if not txns:
            return
        out = [t for t in txns if abs(num(t.get("debit")) - amt) <= max(1, 0.01 * amt) and (not epc_key or epc_key in str(t.get("narration", "")).lower())]
        if not out:
            r.findings.append(self.finding("SOL_MARGIN_NOT_TRACED", S.AMBER, "Margin payment not found in bank statement",
                                           f"Receipt says {inr(amt)} paid to {epc}, but no matching debit appears.", [receipt.filename]))
            return
        traced = self.finding("SOL_MARGIN_TRACED", S.GREEN, f"Margin {inr(amt)} traced to EPC from borrower's account", str(out[0].get("narration", "")))
        d0 = to_date(out[0].get("date")) or paid_on
        if not d0:
            r.findings.append(traced)
            return
        window = timedelta(days=ctx.t("solar", "margin_roundtrip_window_days"))
        back = 0.0
        hits = []
        for t in txns:
            dt = to_date(t.get("date"))
            cr = num(t.get("credit"))
            nar = str(t.get("narration", "")).lower()
            if dt and d0 < dt <= d0 + window and cr > 0 and epc_key and epc_key in nar:
                back += cr
                hits.append(f"{dt.isoformat()} {t.get('narration')} {inr(cr)}")
        if back >= 0.5 * amt:
            r.findings.append(self.finding("SOL_MARGIN_ROUND_TRIP", S.CRITICAL, "Margin money came back to the borrower",
                                           f"Paid {inr(amt)} to the EPC, then {inr(back)} came back within {window.days} days: " + "; ".join(hits[:4])))
        else:
            r.findings.append(traced)
