"""Supervisor agent: writes the credit appraisal memo (CAM) and the note back to sales.

The recommendation comes from the policy engine. Gemini (if enabled) only writes the
narrative; the recommendation line, amounts and conditions are inserted verbatim
afterwards so the model cannot change them.
"""
from __future__ import annotations

import json

from .. import llm
from ..models import AgentReport, Decision, DocType as D, Recommendation, Severity as S
from .base import Context, inr

LABEL = {
    Recommendation.APPROVE: "Recommend APPROVAL",
    Recommendation.APPROVE_WITH_CONDITIONS: "Recommend APPROVAL WITH CONDITIONS",
    Recommendation.REFER: "REFER to sanctioning authority (deviation needed)",
    Recommendation.PENDING_DOCS: "PENDING: documents required before a credit view",
    Recommendation.DECLINE: "Recommend DECLINE",
}

TITLES = {"investigator": "Background & network", "sources": "Source checks", "kyc": "KYC & identity", "bureau": "Bureau", "solar": "Solar asset, price & contribution",
          "banking": "Bank statement", "financials": "Financials & DSCR", "checklist": "Document checklist"}

ICON = {S.CRITICAL: "[CRITICAL]", S.RED: "[RED FLAG]", S.AMBER: "[WATCH]", S.GREEN: "[POSITIVE]", S.INFO: "[INFO]"}


def mask(v: str | None) -> str:
    v = str(v or "")
    return v[:2] + "•" * max(0, len(v) - 5) + v[-3:] if len(v) > 5 else v


def _header(ctx: Context, decision: Decision) -> str:
    a = lambda k: ctx.f(D.LOAN_APPLICATION, k)  # noqa: E731
    lines = [
        "# Credit Appraisal Memo (AI draft)",
        "",
        f"**Borrower:** {a('entity_name') or '-'} ({a('constitution') or '-'}), PAN {mask(a('pan'))}  ",
        f"**Proposal:** {a('capacity_kw') or '-'} kW rooftop solar, EPC {a('epc_name') or ctx.f(D.SOLAR_QUOTATION, 'epc_name') or '-'}, site {a('site_state') or '-'}  ",
        f"**Requested:** {inr(decision.requested_amount)} for {ctx.facts.get('tenure_months', '-')} months at {ctx.facts.get('rate', '-')}%  ",
        f"**Source checks:** {ctx.sources.name if ctx.sources else 'none (format checks only)'}  ",
        f"**Policy:** {decision.policy_version}" + (" (PLACEHOLDER — not EFL's approved policy)" if ctx.policy.get("placeholder") else ""),
        "",
        f"## Recommendation: {LABEL[decision.recommendation]}",
    ]
    if decision.recommended_amount and decision.recommendation != Recommendation.DECLINE:
        lines.append(f"Recommended amount: **{inr(decision.recommended_amount)}**")
    if decision.grade:
        lines.append(f"Risk grade: **{decision.grade}** ({decision.score}/100)"
                     + (f" · Rate per grid: **{decision.proposed_rate:.2f}%**" if decision.proposed_rate else "")
                     + (f" · Approving authority: **{decision.approving_authority}**" if decision.approving_authority else ""))
    if decision.deviations:
        lines += ["", "**Deviations needing approval:**", ""] + [f"- {x}" for x in decision.deviations]
    if decision.reasons:
        lines += ["", "**Why:**", ""] + [f"- {x}" for x in decision.reasons]
    if decision.conditions:
        lines += ["", "**Conditions:**", ""] + [f"- {c}" for c in decision.conditions]
    return "\n".join(lines)


def _sections_offline(reports: list[AgentReport]) -> str:
    out = []
    for rep in reports:
        if not rep.findings and not rep.summary:
            continue
        out.append(f"\n## {TITLES.get(rep.agent, rep.agent)}\n\n{rep.summary}\n")
        for f in sorted(rep.findings, key=lambda x: [S.CRITICAL, S.RED, S.AMBER, S.INFO, S.GREEN].index(x.severity)):
            out.append(f"- {ICON[f.severity]} **{f.title}**" + (f": {f.detail}" if f.detail else ""))
    return "\n".join(out)


def _sections_gemini(reports: list[AgentReport], decision: Decision) -> str:
    payload = {
        "recommendation": decision.recommendation.value,
        "agents": [{"agent": r.agent, "summary": r.summary, "metrics": r.metrics,
                    "findings": [f.model_dump(mode="json") for f in r.findings]} for r in reports],
    }
    prompt = (
        "You are a senior credit manager at an Indian NBFC writing the body of a credit appraisal memo "
        "for a rooftop solar loan. Use ONLY the facts in the JSON below. Do not add numbers that are not there. "
        "Do not state or change the recommendation; it is written separately. Write these markdown sections with ## headings: "
        "Borrower profile, Bureau, Banking, Financials & DSCR, Solar asset & pricing, Key risks and mitigants, "
        "Questions for the borrower/EPC. Be concise and specific, cite rule codes in brackets for risks.\n\n"
        + json.dumps(payload, default=str)[:60000]
    )
    return "\n" + llm.generate_text(prompt)


def sales_message(ctx: Context, decision: Decision, missing: list[str]) -> str:
    ent = ctx.f(D.LOAN_APPLICATION, "entity_name") or "the borrower"
    lines = [f"File: {ent}", f"Status: {LABEL[decision.recommendation]}"]
    if decision.grade and decision.recommendation != Recommendation.DECLINE:
        lines.append(f"Grade {decision.grade}" + (f", indicative rate {decision.proposed_rate:.2f}%" if decision.proposed_rate else ""))
    if missing:
        lines += ["Please collect:"] + [f"{i}. {m}" for i, m in enumerate(missing, 1)]
    if decision.conditions:
        lines += ["Likely conditions:"] + [f"- {c}" for c in decision.conditions[:6]]
    return "\n".join(lines)


def write_cam(ctx: Context, reports: list[AgentReport], decision: Decision, missing: list[str], mode: str) -> str:
    body = None
    if mode == "gemini":
        try:
            body = _sections_gemini(reports, decision)
        except Exception as e:  # never block the memo on the LLM
            body = _sections_offline(reports) + f"\n\n_(Narrative fell back to template: {type(e).__name__})_"
    if body is None:
        body = _sections_offline(reports)
    tail = ""
    if missing:
        tail = "\n\n## Documents pending\n\n" + "\n".join(f"- {m}" for m in missing)
    footer = ("\n\n---\n_AI-prepared draft for the credit manager. The final decision rests with EFL's sanctioning "
              "authority. Every flag cites its rule; overrides are logged._")
    return _header(ctx, decision) + "\n" + body + tail + footer
