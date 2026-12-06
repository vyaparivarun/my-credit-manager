"""Generates three synthetic loan files (fictional people and companies) for the demo and tests.

  case_a_good      - healthy borrower, fair price, margin paid from own account
  case_b_pending   - documents missing, price on the high side, minor delays
  case_c_decline   - padded invoice, margin money round-tripped, hidden loan

Run:  python samples/make_samples.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.integrations.synthetic import ACCOUNTS, account_transactions, months_back  # noqa: E402
from app.verifiers import gstin_with_checksum  # noqa: E402

OUT = Path(__file__).resolve().parent


def w(case: str, name: str, doc_type: str | None, data) -> None:
    d = OUT / case
    d.mkdir(parents=True, exist_ok=True)
    if name.endswith(".csv"):
        (d / name).write_text(data, encoding="utf-8")
    else:
        (d / name).write_text(f"DOC_TYPE: {doc_type}\n" + yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")


def bank_csv_from(pan, n_months=12, **override):
    """Writes the uploaded-statement CSV from the shared synthetic account (override = what the borrower edited)."""
    a = {**ACCOUNTS[pan], **override}
    rows = account_transactions(pan, n_months, **override)
    m = months_back(n_months)
    head = ["# DOC_TYPE: bank_statement", f"# account_holder: {a['holder']}", f"# bank: {a['bank']}",
            f"# account_last4: {a['last4']}", f"# period_from: {m[0][0]}-{m[0][1]:02d}-01", "# period_to: 2026-11-30",
            "date,narration,debit,credit,balance"]
    body = [f"{r['date']},{r['narration']},{r['debit'] or ''},{r['credit'] or ''},{r['balance']}" for r in rows]
    return "\n".join(head + body) + "\n"


def bom(cap, total, module="Waaree 540Wp Mono PERC", inverter="Sungrow 50kW"):
    parts = [("Solar PV modules", module, 0.52), ("Grid-tie inverter", inverter, 0.14), ("Module mounting structure (HDG)", "Local fab", 0.12),
             ("DC & AC cabling", "Polycab", 0.06), ("ACDB/DCDB, earthing, LA", "Havells", 0.05), ("Installation & commissioning", "EPC", 0.07),
             ("Net-metering liaison & monitoring", "EPC", 0.04)]
    items, run = [], 0
    for i, (it, mk, share) in enumerate(parts):
        amt = round(total * share) if i < len(parts) - 1 else total - run
        run += amt
        items.append({"item": it, "make": mk, "qty": 1, "unit": "lot", "unit_price": amt, "amount": amt})
    return items


def case_a():
    c = "case_a_good"
    pan = "AAKCS4821M"
    gst = gstin_with_checksum("24" + pan + "1Z")
    epc_gst = gstin_with_checksum("24AAQCS9182L1Z")
    cap, total, loan = 100, 4600000, 3680000
    ent = "Shree Ambica Polymers Pvt Ltd"
    w(c, "loan_application.txt", "loan_application", {"applicant_name": "Rakesh Patel", "entity_name": ent, "constitution": "pvt_ltd", "pan": pan, "gstin": gst,
      "loan_amount": loan, "tenure_months": 60, "interest_rate": 11.5, "capacity_kw": cap, "project_cost": total, "borrower_contribution": total - loan,
      "site_address": "Plot 41, GIDC Vatva, Ahmedabad", "site_state": "Gujarat", "epc_name": "Suryoday Solar Solutions", "cin": "U25209GJ2014PTC080117",
      "bank_account_number": "50100233073307", "ifsc": "HDFC0000123", "bureau_consent_ref": "CNS-A-20261201", "aa_consent_handle": "AA-A-7781"})
    w(c, "pan_card.txt", "pan_card", {"name": "SHREE AMBICA POLYMERS PRIVATE LIMITED", "pan": pan, "dob_or_incorporation": "2014-06-18"})
    w(c, "aadhaar_director.txt", "aadhaar", {"name": "Rakesh Patel", "aadhaar_last4": "4417", "address": "Satellite, Ahmedabad"})
    w(c, "gst_certificate.txt", "gst_certificate", {"gstin": gst, "legal_name": "SHREE AMBICA POLYMERS PRIVATE LIMITED", "trade_name": "Shree Ambica Polymers",
      "state": "Gujarat", "status": "Active", "registration_date": "2017-07-01", "constitution": "Private Limited Company"})
    w(c, "bureau_report.txt", "bureau_report", {"bureau": "CIBIL", "name": "Shree Ambica Polymers Pvt Ltd", "pan": pan, "score": 782, "report_date": "2026-11-28",
      "enquiries_6m": 2, "accounts": [
          {"lender": "HDFC Bank", "type": "Term loan", "sanctioned": 2500000, "outstanding": 1400000, "emi": 35000, "status": "active", "max_dpd_12m": 0, "max_dpd_ever": 0},
          {"lender": "Tata Capital", "type": "Machinery loan", "sanctioned": 1500000, "outstanding": 700000, "emi": 25000, "status": "active", "max_dpd_12m": 0, "max_dpd_ever": 0},
          {"lender": "ICICI Bank", "type": "Cash credit", "sanctioned": 3000000, "outstanding": 0, "emi": 0, "status": "closed", "max_dpd_12m": 0, "max_dpd_ever": 0}]})
    w(c, "financials_itr.txt", "financials", {"entity_name": "Shree Ambica Polymers Pvt Ltd", "years": [
        {"fy": "FY2024-25", "turnover": 21500000, "net_profit": 780000, "depreciation": 290000, "interest": 260000, "total_debt": 2600000, "net_worth": 6100000},
        {"fy": "FY2025-26", "turnover": 24000000, "net_profit": 900000, "depreciation": 300000, "interest": 250000, "total_debt": 2100000, "net_worth": 7000000}]})
    w(c, "gst_returns.txt", "gst_returns", {"gstin": gst, "period_from": "2025-12", "period_to": "2026-11",
      "months": [{"month": f"{y}-{m:02d}", "taxable_turnover": 2000000 + (m * 13000)} for y, m in months_back(12)]})
    w(c, "quotation_suryoday.txt", "solar_quotation", {"epc_name": "Suryoday Solar Solutions", "epc_gstin": epc_gst, "quote_date": "2026-10-20", "capacity_kw": cap,
      "total_amount": total, "module_make": "Waaree", "module_wattage": 540, "module_type": "non-DCR", "inverter_make": "Sungrow",
      "line_items": bom(cap, total), "site_address": "Plot 41, GIDC Vatva, Ahmedabad", "site_state": "Gujarat", "warranty_years": 25})
    w(c, "electricity_bill.txt", "electricity_bill", {"consumer_name": "Shree Ambica Polymers Pvt Ltd", "consumer_number": "TP-77812090", "discom": "Torrent Power",
      "address": "Plot 41, GIDC Vatva", "sanctioned_load_kw": 150, "tariff_category": "LTP", "avg_tariff_per_unit": 8.5,
      "monthly_units": [{"month": f"{y}-{m:02d}", "units": 13500 + (m % 4) * 600} for y, m in months_back(12)], "latest_bill_amount": 121000})
    w(c, "property_ownership.txt", "property_proof", {"owner_name": "Shree Ambica Polymers Pvt Ltd", "address": "Plot 41, GIDC Vatva", "ownership": "owned", "document_kind": "GIDC allotment letter"})
    w(c, "margin_receipt.txt", "margin_receipt", {"payer_name": ent, "payee_name": "Suryoday Solar Solutions", "amount": total - loan, "date": "2026-11-10",
      "mode": "RTGS", "utr_or_ref": "HDFCR52026111000812", "paid_from_account_last4": "3307"})
    w(c, "bank_statement_hdfc.csv", None, bank_csv_from("AAKCS4821M"))


def case_b():
    c = "case_b_pending"
    pan = "BKPPP7731Q"
    gst = gstin_with_checksum("27" + pan + "1Z")
    epc_gst = gstin_with_checksum("27AAHFG2210P1Z")
    cap, total, loan = 50, 3000000, 2300000
    ent = "Patil Engineering Works"
    w(c, "loan_application.txt", "loan_application", {"applicant_name": "Sanjay Patil", "entity_name": ent, "constitution": "proprietorship", "pan": pan, "gstin": gst,
      "loan_amount": loan, "tenure_months": 60, "interest_rate": 12.5, "capacity_kw": cap, "project_cost": total, "borrower_contribution": total - loan,
      "site_address": "Gat 112, Chakan MIDC, Pune", "site_state": "Maharashtra", "epc_name": "GreenGrid Power",
      "bank_account_number": "38801218812", "ifsc": "SBIN0004321", "bureau_consent_ref": "CNS-B-20261201", "aa_consent_handle": "AA-B-1204"})
    w(c, "pan_card.txt", "pan_card", {"name": "SANJAY RAMESH PATIL", "pan": pan, "dob_or_incorporation": "1981-03-09"})
    w(c, "gst_certificate.txt", "gst_certificate", {"gstin": gst, "legal_name": "SANJAY RAMESH PATIL", "trade_name": "PATIL ENGINEERING WORKS",
      "state": "Maharashtra", "status": "Active", "registration_date": "2019-02-14", "constitution": "Proprietorship"})
    w(c, "bureau_report.txt", "bureau_report", {"bureau": "CIBIL", "name": "Sanjay Ramesh Patil", "pan": pan, "score": 721, "report_date": "2026-11-25", "enquiries_6m": 8,
      "accounts": [
          {"lender": "Bajaj Finance", "type": "Business loan", "sanctioned": 1200000, "outstanding": 650000, "emi": 31000, "status": "active", "max_dpd_12m": 15, "max_dpd_ever": 15},
          {"lender": "SBI", "type": "Credit card", "sanctioned": 200000, "outstanding": 60000, "emi": 0, "status": "active", "max_dpd_12m": 0, "max_dpd_ever": 0}]})
    w(c, "financials_itr.txt", "financials", {"entity_name": "Patil Engineering Works", "years": [
        {"fy": "FY2025-26", "turnover": 14200000, "net_profit": 1150000, "depreciation": 180000, "interest": 140000, "total_debt": 650000, "net_worth": 3900000}]})
    w(c, "quotation_greengrid.txt", "solar_quotation", {"epc_name": "GreenGrid Power", "epc_gstin": epc_gst, "quote_date": "2026-11-02", "capacity_kw": cap,
      "total_amount": total, "module_make": "Adani", "module_wattage": 550, "module_type": "non-DCR", "inverter_make": "Growatt",
      "line_items": bom(cap, total, "Adani 550Wp", "Growatt 50kW"), "site_state": "Maharashtra", "warranty_years": 25})
    w(c, "electricity_bill.txt", "electricity_bill", {"consumer_name": "Patil Engineering Works", "consumer_number": "170019922831", "discom": "MSEDCL",
      "sanctioned_load_kw": 45, "tariff_category": "LT-V B", "avg_tariff_per_unit": 9.8,
      "monthly_units": [{"month": f"{y}-{m:02d}", "units": 5400 + (m % 3) * 300} for y, m in months_back(12)], "latest_bill_amount": 58000})
    w(c, "bank_statement_sbi.csv", None, bank_csv_from("BKPPP7731Q", 9))


def case_c():
    c = "case_c_decline"
    pan = "AAJFM5520R"
    gst = gstin_with_checksum("24" + pan + "1Z")
    epc_gst = gstin_with_checksum("24AAFCB6634N1Z")
    cap, total, loan = 100, 7500000, 6000000
    ent = "Mehta Textile Processors"
    margin = total - loan
    w(c, "loan_application.txt", "loan_application", {"applicant_name": "Hitesh Mehta", "entity_name": ent, "constitution": "partnership", "pan": pan, "gstin": gst,
      "loan_amount": loan, "tenure_months": 72, "interest_rate": 12.0, "capacity_kw": cap, "project_cost": total, "borrower_contribution": margin,
      "site_address": "Pandesara GIDC, Surat", "site_state": "Gujarat", "epc_name": "Brightline Energy",
      "bank_account_number": "921020045521", "ifsc": "UTIB0000456", "bureau_consent_ref": "CNS-C-20261201", "aa_consent_handle": "AA-C-5530",
      "key_persons": [{"name": "Jignesh Mehta", "role": "Partner"}]})
    w(c, "pan_card.txt", "pan_card", {"name": "MEHTA TEXTILE PROCESSORS", "pan": pan, "dob_or_incorporation": "2012-01-05"})
    w(c, "aadhaar_partner.txt", "aadhaar", {"name": "Hitesh Mehta", "aadhaar_last4": "9021", "address": "Athwa, Surat"})
    w(c, "gst_certificate.txt", "gst_certificate", {"gstin": gst, "legal_name": "MEHTA TEXTILE PROCESSORS", "trade_name": "Mehta Textile Processors",
      "state": "Gujarat", "status": "Active", "registration_date": "2017-07-01", "constitution": "Partnership"})
    w(c, "bureau_report.txt", "bureau_report", {"bureau": "CIBIL", "name": "Mehta Textile Processors", "pan": pan, "score": 738, "report_date": "2026-11-27", "enquiries_6m": 4,
      "accounts": [{"lender": "Axis Bank", "type": "Term loan", "sanctioned": 3000000, "outstanding": 1900000, "emi": 52000, "status": "active", "max_dpd_12m": 0, "max_dpd_ever": 0}]})
    w(c, "financials_itr.txt", "financials", {"entity_name": "Mehta Textile Processors", "years": [
        {"fy": "FY2024-25", "turnover": 31000000, "net_profit": 1050000, "depreciation": 420000, "interest": 380000, "total_debt": 4100000, "net_worth": 5200000},
        {"fy": "FY2025-26", "turnover": 29500000, "net_profit": 720000, "depreciation": 410000, "interest": 360000, "total_debt": 3800000, "net_worth": 5600000}]})
    w(c, "quotation_brightline.txt", "solar_quotation", {"epc_name": "Brightline Energy", "epc_gstin": epc_gst, "quote_date": "2026-10-28", "capacity_kw": cap,
      "total_amount": total, "module_make": "Premier", "module_wattage": 545, "inverter_make": "Solis",
      "line_items": [{"item": "Complete 100 kW solar system", "make": "Various", "qty": 1, "unit": "lot", "unit_price": total, "amount": total}],
      "site_state": "Gujarat", "warranty_years": 25})
    w(c, "electricity_bill.txt", "electricity_bill", {"consumer_name": "Mehta Textile Processors", "consumer_number": "DG-55102877", "discom": "DGVCL",
      "sanctioned_load_kw": 200, "avg_tariff_per_unit": 8.2, "monthly_units": [{"month": f"{y}-{m:02d}", "units": 9800} for y, m in months_back(12)]})
    w(c, "property_lease.txt", "property_proof", {"owner_name": "Nilesh Shah", "address": "Pandesara GIDC, Surat", "ownership": "leased", "lease_years_remaining": 4, "document_kind": "Registered lease deed"})
    w(c, "margin_receipt.txt", "margin_receipt", {"payer_name": ent, "payee_name": "Brightline Energy", "amount": margin, "date": "2026-11-04", "mode": "NEFT",
      "utr_or_ref": "AXISN2026110400771", "paid_from_account_last4": "5521"})
    w(c, "bank_statement_axis.csv", None, bank_csv_from("AAJFM5520R"))


def case_d():
    """Looks perfect on paper. The live bureau pull and Account Aggregator show the uploads were edited."""
    c = "case_d_tampered"
    pan = "AAHCR3390D"
    gst = gstin_with_checksum("24" + pan + "1Z")
    epc_gst = gstin_with_checksum("24AAKCS7710E1Z")
    cap, total, loan = 80, 3800000, 3040000
    ent = "Riddhi Foods Pvt Ltd"
    w(c, "loan_application.txt", "loan_application", {"applicant_name": "Kunal Rathod", "entity_name": ent, "constitution": "pvt_ltd", "pan": pan, "gstin": gst,
      "loan_amount": loan, "tenure_months": 60, "interest_rate": 11.75, "capacity_kw": cap, "project_cost": total, "borrower_contribution": total - loan,
      "site_address": "Plot 7, Sachin GIDC, Surat", "site_state": "Gujarat", "epc_name": "Sunshine Rooftop", "cin": "U15400GJ2018PTC101552",
      "bank_account_number": "4411806604", "ifsc": "KKBK0002210", "bureau_consent_ref": "CNS-D-20261202", "aa_consent_handle": "AA-D-9902"})
    w(c, "pan_card.txt", "pan_card", {"name": "RIDDHI FOODS PRIVATE LIMITED", "pan": pan, "dob_or_incorporation": "2018-03-22"})
    w(c, "aadhaar_director.txt", "aadhaar", {"name": "Kunal Rathod", "aadhaar_last4": "3150", "address": "Adajan, Surat"})
    w(c, "gst_certificate.txt", "gst_certificate", {"gstin": gst, "legal_name": "RIDDHI FOODS PRIVATE LIMITED", "trade_name": "Riddhi Foods",
      "state": "Gujarat", "status": "Active", "registration_date": "2018-04-10", "constitution": "Private Limited Company"})
    # The EDITED bureau copy: higher score, two loans removed.
    w(c, "bureau_report.txt", "bureau_report", {"bureau": "CIBIL", "name": "Riddhi Foods Pvt Ltd", "pan": pan, "score": 791, "report_date": "2026-11-26", "enquiries_6m": 1,
      "accounts": [{"lender": "Kotak Mahindra Bank", "type": "Working capital", "sanctioned": 1800000, "outstanding": 1100000, "emi": 28000, "status": "active", "max_dpd_12m": 0, "max_dpd_ever": 0}]})
    w(c, "financials_itr.txt", "financials", {"entity_name": "Riddhi Foods Pvt Ltd", "years": [
        {"fy": "FY2024-25", "turnover": 22800000, "net_profit": 1100000, "depreciation": 240000, "interest": 210000, "total_debt": 1500000, "net_worth": 4800000},
        {"fy": "FY2025-26", "turnover": 25200000, "net_profit": 1300000, "depreciation": 250000, "interest": 200000, "total_debt": 1100000, "net_worth": 5600000}]})
    w(c, "quotation_sunshine.txt", "solar_quotation", {"epc_name": "Sunshine Rooftop", "epc_gstin": epc_gst, "quote_date": "2026-11-01", "capacity_kw": cap,
      "total_amount": total, "module_make": "Vikram", "module_wattage": 545, "module_type": "non-DCR", "inverter_make": "Sungrow",
      "line_items": bom(cap, total, "Vikram 545Wp", "Sungrow 80kW"), "site_state": "Gujarat", "warranty_years": 25})
    w(c, "electricity_bill.txt", "electricity_bill", {"consumer_name": "Riddhi Foods Pvt Ltd", "consumer_number": "DG-66120341", "discom": "DGVCL",
      "sanctioned_load_kw": 120, "avg_tariff_per_unit": 8.4, "monthly_units": [{"month": f"{y}-{m:02d}", "units": 10500} for y, m in months_back(12)]})
    w(c, "property_ownership.txt", "property_proof", {"owner_name": "Riddhi Foods Pvt Ltd", "address": "Plot 7, Sachin GIDC", "ownership": "owned", "document_kind": "Sale deed"})
    w(c, "margin_receipt.txt", "margin_receipt", {"payer_name": ent, "payee_name": "Sunshine Rooftop", "amount": total - loan, "date": "2026-11-12", "mode": "IMPS",
      "utr_or_ref": "KKBKI2026111200310", "paid_from_account_last4": "6604"})
    # The EDITED bank statement: credits inflated to ~21 L/month and the Lendingkart EMI removed.
    w(c, "bank_statement_kotak.csv", None, bank_csv_from(pan, monthly_credit=2100000, emis={"KOTAK BANK": (5, 28000)}, opening=1400000))


if __name__ == "__main__":
    case_a(); case_b(); case_c(); case_d()
    print("samples written to", OUT)
