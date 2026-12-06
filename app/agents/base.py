"""Shared context and helpers for the specialist agents."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from ..models import AgentReport, DocType, Document, Finding, Severity
from ..verifiers import Verifier


@dataclass
class Context:
    docs: list[Document]
    policy: dict
    verifier: Verifier
    sources: Any = None   # app.integrations DataSources, or None for format checks only
    today: date = field(default_factory=date.today)
    facts: dict[str, Any] = field(default_factory=dict)  # shared numbers agents pass on (EMIs, savings...)

    def first(self, dt: DocType) -> Document | None:
        for d in self.docs:
            if d.doc_type == dt and not d.superseded_by:
                return d
        return None

    def all(self, dt: DocType, include_superseded: bool = False) -> list[Document]:
        return [d for d in self.docs if d.doc_type == dt and (include_superseded or not d.superseded_by)]

    def f(self, dt: DocType, key: str, default: Any = None) -> Any:
        d = self.first(dt)
        if d is None:
            return default
        v = d.fields.get(key, default)
        return default if v in (None, "") else v

    def t(self, *path: str) -> Any:
        node: Any = self.policy["thresholds"]
        for p in path:
            node = node[p]
        return node


class Agent:
    name = "agent"
    title = "Agent"

    def run(self, ctx: Context) -> AgentReport:  # pragma: no cover
        raise NotImplementedError

    # helpers -------------------------------------------------------------
    def finding(self, code: str, severity: Severity, title: str, detail: str = "", evidence: list[str] | None = None) -> Finding:
        return Finding(agent=self.name, code=code, severity=severity, title=title, detail=detail, evidence=evidence or [])


def num(v: Any, default: float = 0.0) -> float:
    if v is None or v == "":
        return default
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(",", "").replace("₹", "").strip())
    except ValueError:
        return default


def to_date(v: Any) -> date | None:
    if isinstance(v, date):
        return v
    if not v:
        return None
    s = str(v).strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y-%m", "%d %b %Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


_SUFFIXES = r"\b(private|pvt|limited|ltd|llp|m/s|ms|the|co|company|and|&)\b"


def norm_name(s: Any) -> str:
    s = str(s or "").lower()
    s = re.sub(r"[^a-z0-9& ]", " ", s)
    s = re.sub(_SUFFIXES, " ", s)
    return " ".join(s.split())


def names_match(a: Any, b: Any) -> bool:
    na, nb = norm_name(a), norm_name(b)
    if not na or not nb:
        return True  # nothing to compare
    if na == nb or na in nb or nb in na:
        return True
    ta, tb = set(na.split()), set(nb.split())
    return len(ta & tb) / max(1, min(len(ta), len(tb))) >= 0.75


def emi(principal: float, annual_rate_pct: float, months: int) -> float:
    if principal <= 0 or months <= 0:
        return 0.0
    r = annual_rate_pct / 1200.0
    if r == 0:
        return principal / months
    return principal * r * (1 + r) ** months / ((1 + r) ** months - 1)


def inr(x: float | None) -> str:
    """Indian-style grouping: 12,34,567."""
    if x is None:
        return "-"
    neg = x < 0
    s = f"{abs(round(x)):d}"
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        head = ",".join([head[max(0, i - 2):i] for i in range(len(head), 0, -2)][::-1])
        s = head + "," + tail
    return ("-" if neg else "") + "₹" + s
