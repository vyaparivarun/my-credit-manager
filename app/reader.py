"""Document Reader agent: works out what each uploaded file is and pulls out its fields.

Gemini mode: sends the PDF/image to Gemini with the field specs below.
Offline mode: reads the demo text formats in samples/ (a `DOC_TYPE:` header then YAML,
or a CSV bank statement with `# key: value` header lines). Offline mode exists so the
whole pipeline can be demoed and tested without an API key or real customer data.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import mimetypes
from typing import Any

import yaml

from . import llm
from .models import DocType, Document

# What to extract from each document type. Used verbatim in the Gemini prompt.
FIELD_SPECS: dict[DocType, str] = {
    DocType.LOAN_APPLICATION: "applicant_name, entity_name, constitution (proprietorship/partnership/pvt_ltd/llp), pan, gstin, mobile, loan_amount (INR), tenure_months, interest_rate (% p.a.), capacity_kw, project_cost (INR), borrower_contribution (INR), site_address, site_state, epc_name, cin (companies/LLPs), udyam_number, bank_account_number (repayment account), ifsc, bureau_consent_ref (reference of signed bureau consent), aa_consent_handle (Account Aggregator consent id), key_persons: list of {name, role (director/partner/guarantor/CFO...), din, pan}",
    DocType.PAN_CARD: "name, pan, dob_or_incorporation (YYYY-MM-DD), father_name",
    DocType.AADHAAR: "name, aadhaar_last4 (only last 4 digits, never the full number), address, dob",
    DocType.GST_CERTIFICATE: "gstin, legal_name, trade_name, address, state, status (Active/Cancelled/Suspended), registration_date (YYYY-MM-DD), constitution",
    DocType.UDYAM: "udyam_number, enterprise_name, category (micro/small/medium), incorporation_date (YYYY-MM-DD)",
    DocType.BANK_STATEMENT: "account_holder, bank, account_last4, period_from, period_to, transactions: list of {date YYYY-MM-DD, narration, debit, credit, balance}",
    DocType.BUREAU_REPORT: "bureau (CIBIL/Experian/CRIF/Equifax), name, pan, score, report_date, enquiries_6m, accounts: list of {lender, type, sanctioned, outstanding, emi, status (active/closed/written_off/settled/suit_filed), max_dpd_12m, max_dpd_ever, guarantor (true/false)}",
    DocType.FINANCIALS: "entity_name, years: list of {fy (e.g. FY2025-26), turnover, net_profit, depreciation, interest, total_debt, net_worth} (audited financials or ITR computation)",
    DocType.GST_RETURNS: "gstin, period_from, period_to, months: list of {month YYYY-MM, taxable_turnover}",
    DocType.SOLAR_QUOTATION: "epc_name, epc_gstin, quote_date, capacity_kw, total_amount (INR incl. GST), module_make, module_wattage, module_type (DCR/non-DCR), inverter_make, line_items: list of {item, make, qty, unit, unit_price, amount}, site_address, site_state, warranty_years",
    DocType.ELECTRICITY_BILL: "consumer_name, consumer_number, discom, address, sanctioned_load_kw, tariff_category, avg_tariff_per_unit (INR/kWh), monthly_units: list of {month YYYY-MM, units}, latest_bill_amount",
    DocType.PROPERTY_PROOF: "owner_name, address, ownership (owned/leased/rented), lease_years_remaining (number, if leased), document_kind",
    DocType.MARGIN_RECEIPT: "payer_name, payee_name, amount, date (YYYY-MM-DD), mode (NEFT/RTGS/UPI/cheque/cash), utr_or_ref, paid_from_account_last4",
}

_GEMINI_PROMPT = """You are the document-reading clerk in an Indian NBFC's credit team.
Identify which ONE document type this file is, then extract its fields exactly as printed.
Allowed doc types and their fields:
{specs}
Rules:
- Return JSON: {{"doc_type": <type or "unknown">, "confidence": 0-1, "fields": {{...}}, "notes": [strings]}}.
- Amounts as plain numbers in INR (no commas, no symbols). Dates as YYYY-MM-DD.
- If a field is not on the document, omit it. Never guess or invent values.
- For Aadhaar, record only the last 4 digits.
- In "notes", mention anything that looks edited, cut off, blurred, mismatched fonts, or unsigned.
"""


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _guess_type_from_name(filename: str) -> DocType:
    name = filename.lower()
    rules = [
        ("bureau", DocType.BUREAU_REPORT), ("cibil", DocType.BUREAU_REPORT), ("crif", DocType.BUREAU_REPORT),
        ("statement", DocType.BANK_STATEMENT), ("bank", DocType.BANK_STATEMENT),
        ("gstr", DocType.GST_RETURNS), ("gst_return", DocType.GST_RETURNS),
        ("gst", DocType.GST_CERTIFICATE), ("udyam", DocType.UDYAM), ("pan", DocType.PAN_CARD),
        ("aadhaar", DocType.AADHAAR), ("aadhar", DocType.AADHAAR),
        ("itr", DocType.FINANCIALS), ("financial", DocType.FINANCIALS), ("balance", DocType.FINANCIALS),
        ("quote", DocType.SOLAR_QUOTATION), ("quotation", DocType.SOLAR_QUOTATION), ("bom", DocType.SOLAR_QUOTATION),
        ("electric", DocType.ELECTRICITY_BILL), ("bill", DocType.ELECTRICITY_BILL),
        ("property", DocType.PROPERTY_PROOF), ("lease", DocType.PROPERTY_PROOF), ("ownership", DocType.PROPERTY_PROOF),
        ("margin", DocType.MARGIN_RECEIPT), ("receipt", DocType.MARGIN_RECEIPT),
        ("application", DocType.LOAN_APPLICATION),
    ]
    for key, dt in rules:
        if key in name:
            return dt
    return DocType.UNKNOWN


def _num(v: Any) -> Any:
    if isinstance(v, str):
        s = v.replace(",", "").replace("₹", "").strip()
        try:
            return float(s) if "." in s else int(s)
        except ValueError:
            return v
    return v


def _read_offline(filename: str, data: bytes) -> Document:
    text = data.decode("utf-8", errors="replace")
    doc_type = DocType.UNKNOWN
    fields: dict[str, Any] = {}

    if filename.lower().endswith(".csv"):
        header: dict[str, Any] = {}
        body_lines = []
        for line in text.splitlines():
            if line.startswith("#"):
                k, _, v = line[1:].partition(":")
                header[k.strip()] = v.strip()
            elif line.strip():
                body_lines.append(line)
        doc_type = DocType(header.pop("DOC_TYPE", _guess_type_from_name(filename).value))
        fields.update({k: _num(v) for k, v in header.items()})
        rows = list(csv.DictReader(io.StringIO("\n".join(body_lines))))
        fields["transactions"] = [
            {k: (_num(v) if k in ("debit", "credit", "balance") else v) for k, v in r.items()} for r in rows
        ]
        for t in fields["transactions"]:
            for k in ("debit", "credit"):
                if t.get(k) in ("", None):
                    t[k] = 0
    else:
        lines = text.splitlines()
        if lines and lines[0].startswith("DOC_TYPE:"):
            doc_type = DocType(lines[0].split(":", 1)[1].strip())
            body = "\n".join(lines[1:])
        else:
            doc_type = _guess_type_from_name(filename)
            body = text
        try:
            parsed = yaml.safe_load(body) or {}
            fields = parsed if isinstance(parsed, dict) else {"raw_text": body[:2000]}
        except yaml.YAMLError:
            fields = {"raw_text": body[:2000]}

    return Document(filename=filename, doc_type=doc_type, fields=fields, sha256=_sha(data), read_by="offline")


def _read_gemini(filename: str, data: bytes) -> Document:
    mime = mimetypes.guess_type(filename)[0] or "application/pdf"
    if mime.startswith("text/") or filename.lower().endswith((".csv", ".txt", ".yaml")):
        # Text files: give Gemini the text directly.
        prompt = _GEMINI_PROMPT.format(specs=_specs_text()) + "\n\nDOCUMENT TEXT:\n" + data.decode("utf-8", "replace")[:60000]
        out = llm.generate_json(prompt)
    else:
        out = llm.generate_json(_GEMINI_PROMPT.format(specs=_specs_text()), file_bytes=data, mime_type=mime)
    try:
        doc_type = DocType(out.get("doc_type", "unknown"))
    except ValueError:
        doc_type = DocType.UNKNOWN
    fields = out.get("fields") or {}
    return Document(
        filename=filename, doc_type=doc_type, fields=fields, sha256=_sha(data), read_by="gemini",
        confidence=float(out.get("confidence", 0.0) or 0.0), notes=list(out.get("notes") or []),
    )


def _specs_text() -> str:
    return "\n".join(f"- {dt.value}: {spec}" for dt, spec in FIELD_SPECS.items())


def read_document(filename: str, data: bytes, mode: str) -> Document:
    if mode == "gemini":
        try:
            return _read_gemini(filename, data)
        except Exception as e:  # fall back so one bad file doesn't stop the case
            doc = _read_offline(filename, data) if _looks_like_demo(data) else Document(
                filename=filename, sha256=_sha(data), read_by="failed")
            doc.notes.append(f"Gemini read failed: {type(e).__name__}: {e}"[:300])
            return doc
    return _read_offline(filename, data)


def _looks_like_demo(data: bytes) -> bool:
    head = data[:200].decode("utf-8", "ignore")
    return "DOC_TYPE" in head


def docs_by_type(docs: list[Document]) -> dict[DocType, list[Document]]:
    out: dict[DocType, list[Document]] = {}
    for d in docs:
        out.setdefault(d.doc_type, []).append(d)
    return out


def dumps(obj: Any) -> str:
    return json.dumps(obj, indent=1, default=str, ensure_ascii=False)
