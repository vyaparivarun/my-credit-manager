"""Policy engine: turns agent findings into a recommendation using EFL's rules (YAML).

Deterministic on purpose: the same file always gets the same answer and every
outcome cites a rule id. The LLM never decides.
"""
from __future__ import annotations

from pathlib import Path

import yaml

from .models import AgentReport, Decision, PolicyHit, Recommendation, Severity

DEFAULT_OUTCOME = {Severity.CRITICAL: "decline", Severity.RED: "refer", Severity.AMBER: "condition"}


def load_policy(path: Path) -> dict:
    with open(path, encoding="utf-8") as fh:
        pol = yaml.safe_load(fh)
    pol["_rules_by_code"] = {r["code"]: r for r in pol.get("rules", [])}
    return pol


def decide(policy: dict, reports: list[AgentReport], missing_docs: list[str], facts: dict) -> Decision:
    hits: list[PolicyHit] = []
    conditions: list[str] = []
    for rep in reports:
        for f in rep.findings:
            if f.severity in (Severity.GREEN, Severity.INFO):
                continue
            rule = policy["_rules_by_code"].get(f.code)
            outcome = rule["outcome"] if rule else DEFAULT_OUTCOME[f.severity]
            rule_id = rule["id"] if rule else f"DEFAULT-{f.severity.value.upper()}"
            hits.append(PolicyHit(rule_id=rule_id, outcome=outcome, message=f"{f.title}", source_finding=f.code))
            if outcome == "condition":
                text = (rule or {}).get("condition") or f.title
                if text not in conditions:
                    conditions.append(text)

    outcomes = {h.outcome for h in hits}
    mandatory_missing = [m for m in missing_docs if "before disbursal" not in m]
    if "decline" in outcomes:
        rec = Recommendation.DECLINE
    elif mandatory_missing:
        rec = Recommendation.PENDING_DOCS
    elif "refer" in outcomes:
        rec = Recommendation.REFER
    elif "condition" in outcomes:
        rec = Recommendation.APPROVE_WITH_CONDITIONS
    else:
        rec = Recommendation.APPROVE

    order = {"decline": 0, "refer": 1, "condition": 2}
    reasons = list(dict.fromkeys(f"[{h.rule_id}] {h.message}" for h in sorted(hits, key=lambda h: order.get(h.outcome, 3)) if h.outcome in ("decline", "refer")))
    if rec == Recommendation.PENDING_DOCS:
        reasons.insert(0, f"{len(mandatory_missing)} required document(s) missing")

    decision = Decision(
        recommendation=rec,
        policy_version=f"{policy.get('id')} v{policy.get('version')}",
        hits=hits,
        conditions=conditions,
        requested_amount=facts.get("requested_amount"),
        recommended_amount=None if rec == Recommendation.DECLINE else facts.get("recommended_amount", facts.get("requested_amount")),
        reasons=reasons,
    )
    structure(policy, decision, reports, facts)
    return decision


GRADE_ORDER = ["A", "B", "C", "D", "E"]


def _band_high(value, bands):
    for threshold, pts in bands:
        if value >= threshold:
            return pts
    return 0


def _band_low(value, bands):
    for limit, pts in bands:
        if value <= limit:
            return pts
    return 0


def structure(policy: dict, d: Decision, reports: list[AgentReport], facts: dict) -> None:
    """Decision hat: score -> grade -> rate, deviations, and who can approve."""
    g = policy.get("grading")
    if not g:
        return
    m: dict = {}
    for rep in reports:
        m.update({f"{rep.agent}.{k}": v for k, v in rep.metrics.items()})
    parts: dict[str, float] = {}
    if m.get("bureau.min_score") is not None:
        parts["Bureau score"] = _band_high(m["bureau.min_score"], g["bureau_score"])
    if facts.get("dscr") is not None:
        parts["DSCR"] = _band_high(facts["dscr"], g["dscr"])
    if m.get("kyc.vintage_years") is not None:
        parts["Vintage"] = _band_high(m["kyc.vintage_years"], g["vintage_years"])
    if m.get("solar.borrower_contribution_on_fair_cost") is not None:
        parts["Own contribution"] = _band_high(m["solar.borrower_contribution_on_fair_cost"], g["contribution"])
    if m.get("banking.bounces_6m") is not None:
        parts["Banking conduct"] = _band_low(m["banking.bounces_6m"], g["bounces_6m"])
    pen = g["penalty"]
    sev = [f.severity for r in reports for f in r.findings]
    penalty = (pen["critical"] * sev.count(Severity.CRITICAL) + pen["red"] * sev.count(Severity.RED)
               + min(pen["amber_cap"], pen["amber"] * sev.count(Severity.AMBER)))
    parts["Flags (penalty)"] = -penalty
    # Missing inputs score zero, so an incomplete file can't grade well.
    score = max(0, min(100, round(sum(parts.values()))))
    grade = "E"
    for name in ("A", "B", "C", "D"):
        if score >= g["bands"][name]:
            grade = name
            break
    d.score, d.grade, d.score_breakdown = score, grade, parts

    rate = (policy.get("pricing") or {}).get(grade)
    d.proposed_rate = rate
    if d.recommendation != Recommendation.DECLINE:
        if rate is None:
            d.conditions.append(f"Grade {grade} is outside the pricing grid: not eligible without Credit Committee approval")
        elif facts.get("rate") and facts["rate"] < rate - 1e-9:
            d.conditions.append(f"Price at {rate:.2f}% for grade {grade} (application shows {facts['rate']}%)")

    d.deviations = list(dict.fromkeys(h.message for h in d.hits if h.outcome == "refer"))
    amount = d.recommended_amount or d.requested_amount or 0
    chosen = None
    for row in policy.get("authority", []):
        ok_amt = row["max_amount"] is None or amount <= row["max_amount"]
        ok_dev = row["max_deviations"] is None or len(d.deviations) <= row["max_deviations"]
        ok_grade = GRADE_ORDER.index(grade) <= GRADE_ORDER.index(row["worst_grade"])
        if ok_amt and ok_dev and ok_grade:
            chosen = row["name"]
            break
    pep_floor = policy.get("pep_min_authority")
    if pep_floor and any(h.source_finding in ("INV_PEP", "INV_PEP_LINKED") for h in d.hits):
        names = [r["name"] for r in policy.get("authority", [])]
        if chosen in names and pep_floor in names and names.index(chosen) < names.index(pep_floor):
            chosen = pep_floor
    d.approving_authority = None if d.recommendation == Recommendation.DECLINE else chosen
    if d.recommendation == Recommendation.APPROVE and d.conditions:
        d.recommendation = Recommendation.APPROVE_WITH_CONDITIONS
