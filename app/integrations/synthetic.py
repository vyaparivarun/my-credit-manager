"""Synthetic bank data shared by the sample files and the mock test server.

Each month is generated from its own seed, so a 9-month extract and a 12-month
Account Aggregator fetch of the same fictional account agree on the overlapping months.
"""
from __future__ import annotations

import random
from datetime import date

PERIOD_END = date(2026, 11, 30)


def months_back(n: int, end: date = PERIOD_END) -> list[tuple[int, int]]:
    out = []
    y, m = end.year, end.month
    for _ in range(n):
        out.append((y, m))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return out[::-1]


def gen_transactions(months, monthly_credit, emis: dict, extra: list, seed: int,
                     opening: float = 400000, cash_share: float = 0.05) -> list[dict]:
    """Returns [{date, narration, debit, credit, balance}] for the given months."""
    rows: list[dict] = []
    bal = opening
    for (y, m) in months:
        rnd = random.Random(f"{seed}-{y}-{m}")
        txns = []
        for i in range(6):
            amt = round(monthly_credit / 6 * rnd.uniform(0.8, 1.2), -2)
            nar = ("BY CASH DEPOSIT" if rnd.random() < cash_share else
                   f"NEFT CR CUSTOMER {rnd.choice(['RAJ TRADERS', 'KRISHNA PACK', 'OM INDUSTRIES', 'SAI ENTERPRISES'])}")
            txns.append((date(y, m, min(28, 2 + i * 4)), nar, 0, amt))
        for name, (day, amt) in emis.items():
            txns.append((date(y, m, day), f"NACH DR {name} EMI", amt, 0))
        spend = monthly_credit * 0.80
        for i in range(5):
            txns.append((date(y, m, min(28, 4 + i * 5)),
                         f"RTGS DR SUPPLIER {rnd.choice(['RELIANCE POLYMER', 'GUJ RESINS', 'MAHA STEEL', 'APEX CHEM'])}",
                         round(spend / 5 * rnd.uniform(0.85, 1.1), -2), 0))
        txns.append((date(y, m, 7), "SALARY TRANSFER", round(monthly_credit * 0.06, -2), 0))
        txns.append((date(y, m, 12), "DISCOM ELECTRICITY BILL", round(monthly_credit * 0.05, -2), 0))
        for e in extra:
            if (e[0].year, e[0].month) == (y, m):
                txns.append(e)
        txns.sort(key=lambda t: t[0])
        for d, nar, dr, cr in txns:
            bal = bal - dr + cr
            rows.append({"date": d.isoformat(), "narration": nar, "debit": dr, "credit": cr, "balance": round(bal)})
    return rows


# Fictional accounts used by the samples and by the mock Account Aggregator.
ACCOUNTS = {
    "AAKCS4821M": dict(holder="SHREE AMBICA POLYMERS PVT LTD", bank="HDFC Bank", last4="3307", monthly_credit=2010000,
                       emis={"HDFC BANK": (5, 35000), "TATA CAPITAL": (10, 25000)}, seed=1, opening=1500000,
                       extra=[(date(2026, 11, 10), "RTGS DR SURYODAY SOLAR SOLUTIONS ADVANCE", 920000, 0)]),
    "BKPPP7731Q": dict(holder="PATIL ENGINEERING WORKS", bank="State Bank of India", last4="8812", monthly_credit=1180000,
                       emis={"BAJAJ FINANCE": (3, 31000)}, seed=2, opening=600000, cash_share=0.12,
                       extra=[(date(2026, 8, 3), "NACH RTN BAJAJ FINANCE INSUFFICIENT FUNDS", 0, 0)]),
    "AAJFM5520R": dict(holder="MEHTA TEXTILE PROCESSORS", bank="Axis Bank", last4="5521", monthly_credit=2420000,
                       emis={"AXIS BANK": (6, 52000), "QUICKFUND FINSERV": (9, 41000)}, seed=3, opening=1700000,
                       extra=[(date(2026, 11, 4), "NEFT DR BRIGHTLINE ENERGY MARGIN", 1500000, 0),
                              (date(2026, 11, 19), "NEFT CR BRIGHTLINE ENERGY REFUND", 0, 1450000)]),
    # Case D: the REAL account (what the Account Aggregator returns). The uploaded PDF was inflated.
    "AAHCR3390D": dict(holder="RIDDHI FOODS PVT LTD", bank="Kotak Mahindra Bank", last4="6604", monthly_credit=940000,
                       emis={"KOTAK BANK": (5, 28000), "LENDINGKART": (8, 33000)}, seed=4, opening=150000,
                       extra=[(date(2026, 11, 12), "IMPS DR SUNSHINE ROOFTOP ADVANCE", 760000, 0)]),
}


def account_transactions(pan: str, n_months: int = 12, **override) -> list[dict]:
    a = {**ACCOUNTS[pan], **override}
    return gen_transactions(months_back(n_months), a["monthly_credit"], a["emis"], a.get("extra", []), a["seed"],
                            a.get("opening", 400000), a.get("cash_share", 0.05))
