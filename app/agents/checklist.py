"""Document checklist agent: what's missing, unreadable or needs re-upload."""
from __future__ import annotations

from ..models import AgentReport, DocType, Severity as S
from .base import Agent, Context


class ChecklistAgent(Agent):
    name = "checklist"
    title = "Document checklist"

    def run(self, ctx: Context) -> AgentReport:
        r = AgentReport(agent=self.name)
        present = {d.doc_type for d in ctx.docs}
        for item in ctx.policy.get("required_docs", []):
            if DocType(item["type"]) not in present:
                r.missing_docs.append(item["label"])
        for d in ctx.docs:
            if d.doc_type == DocType.UNKNOWN:
                r.findings.append(self.finding("DOC_UNREADABLE", S.AMBER, f"Couldn't identify '{d.filename}'", "; ".join(d.notes)[:300]))
                r.missing_docs.append(f"Clear copy of '{d.filename}' (couldn't be read or identified)")
            elif d.read_by == "gemini" and d.confidence < 0.6:
                r.findings.append(self.finding("DOC_LOW_CONFIDENCE", S.AMBER, f"Low-confidence read of '{d.filename}'", "Check this document by hand."))
            for n in d.notes:
                if any(w in n.lower() for w in ("edit", "tamper", "mismatch", "font", "overwrit", "blur", "unsigned")):
                    r.findings.append(self.finding("DOC_TAMPER_SIGNAL", S.RED, f"Possible alteration in '{d.filename}'", n))
        r.metrics.update({"documents_received": len(ctx.docs), "required_missing": len(r.missing_docs)})
        r.summary = f"{len(ctx.docs)} documents received; {len(r.missing_docs)} required item(s) missing."
        if not r.missing_docs:
            r.findings.append(self.finding("DOC_COMPLETE", S.GREEN, "All required documents received"))
        return r
