"""Supervisor: walks the file through the credit manager's hats, in order.

BEFORE the review   Receiver (document intake) → Verifier (source checks) → Checker (KYC & identity)
DURING the review   Investigator (people & network) → Bureau reader → Asset judge (solar)
                    → Banker (bank statement) → Analyst (financials)
AFTER the review    Gatekeeper (document checklist) → Policy keeper & Decision-maker (rules, grade,
                    rate, deviations, authority) → Writer (credit memo) → Sales coordinator
                    (requests to sales; re-runs the file when documents arrive)

Order matters: live bureau / Account Aggregator data from the Verifier replaces uploads for
everyone after it, and the Investigator uses the MCA director list the Verifier fetched.
Every step is timed and logged in the case trace.
"""
from __future__ import annotations

import json
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path

from .agents.banking import BankingAgent
from .agents.base import Context
from .agents.bureau import BureauAgent
from .agents.checklist import ChecklistAgent
from .agents.financials import FinancialsAgent
from .agents.investigator import InvestigatorAgent
from .agents.kyc import KycAgent
from .agents.solar import SolarAgent
from .agents.sources import SourcesAgent
from .agents.supervisor import sales_message, write_cam
from .config import settings
from .integrations import get_sources
from .models import AgentReport, CaseRun, DocRequest, Document, HumanDecision, Severity, TraceStep
from .policy import decide, load_policy
from .reader import read_document
from .storage import make_store
from .verifiers import get_verifier

HATS = [
    ("before", "Verifier", SourcesAgent),
    ("before", "Checker", KycAgent),
    ("during", "Investigator", InvestigatorAgent),
    ("during", "Bureau reader", BureauAgent),
    ("during", "Asset judge", SolarAgent),
    ("during", "Banker", BankingAgent),
    ("during", "Analyst", FinancialsAgent),
    ("after", "Gatekeeper", ChecklistAgent),
]

STAGE_TITLES = {"before": "Before the review: is the file complete and real?",
                "during": "During the review: who are they, and can they repay?",
                "after": "After the review: decide and move the file forward"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _flags(rep: AgentReport) -> dict[str, int]:
    return {s.value: n for s in Severity if (n := sum(1 for f in rep.findings if f.severity == s))}


def run_case(files: list[tuple[str, bytes]], mode: str | None = None, today: date | None = None,
             policy_path: Path | None = None, save: bool = True, sources="env",
             parent: CaseRun | None = None) -> tuple[CaseRun, str]:
    mode = mode or settings.resolved_mode()
    policy = load_policy(policy_path or settings.policy_file)
    trace: list[TraceStep] = []

    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=6) as pool:
        docs: list[Document] = list(pool.map(lambda f: read_document(f[0], f[1], mode), files))
    trace.append(TraceStep(stage="before", hat="Receiver", agent="reader", ms=int((time.perf_counter() - t0) * 1000),
                           summary=f"Read {len(docs)} file(s) ({mode})."))

    src = get_sources() if sources == "env" else sources
    ctx = Context(docs=docs, policy=policy, verifier=get_verifier(settings.verifier), sources=src, today=today or date.today())

    reports: list[AgentReport] = []
    for stage, hat, cls in HATS:
        t = time.perf_counter()
        rep = cls().run(ctx)
        rep.stage, rep.hat = stage, hat
        reports.append(rep)
        trace.append(TraceStep(stage=stage, hat=hat, agent=rep.agent, ms=int((time.perf_counter() - t) * 1000),
                               summary=rep.summary, flags=_flags(rep)))

    missing: list[str] = []
    for rep in reports:
        for m in rep.missing_docs:
            if m not in missing:
                missing.append(m)

    t = time.perf_counter()
    decision = decide(policy, reports, missing, ctx.facts)
    trace.append(TraceStep(stage="after", hat="Decision-maker", agent="policy", ms=int((time.perf_counter() - t) * 1000),
                           summary=f"{decision.recommendation.value}; grade {decision.grade} ({decision.score}/100); "
                                   f"approver: {decision.approving_authority or 'n/a'}."))
    t = time.perf_counter()
    cam = write_cam(ctx, reports, decision, missing, mode)
    trace.append(TraceStep(stage="after", hat="Writer", agent="supervisor", ms=int((time.perf_counter() - t) * 1000),
                           summary="Drafted the credit appraisal memo."))

    requests = _track_requests(parent, missing)
    msg = sales_message(ctx, decision, [r.item for r in requests if r.status == "requested"])
    got = [r.item for r in requests if r.status == "received" and r.received_at and parent and r.item in
           {x.item for x in parent.requests if x.status == "requested"}]
    trace.append(TraceStep(stage="after", hat="Sales coordinator", agent="sales_liaison", ms=0,
                           summary=(f"{len(got)} requested document(s) received since v{parent.version}. " if parent else "")
                                   + f"{sum(1 for r in requests if r.status == 'requested')} still requested from sales."))

    run = CaseRun(
        run_id=datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6],
        created_at=_now(), product=policy.get("product", ""), mode=mode,
        model=settings.gemini_model if mode == "gemini" else None,
        sources=src.name if src else "none (format checks only)", sources_live=bool(src and src.live),
        documents=ctx.docs, reports=reports, decision=decision, missing_docs=missing, cam_markdown=cam,
        version=(parent.version + 1) if parent else 1, parent_run_id=parent.run_id if parent else None,
        trace=trace, requests=requests, sales_message=msg,
        human=list(parent.human) if parent else [],
    )
    if save:
        save_run(run, msg, files)
    return run, msg


def _track_requests(parent: CaseRun | None, missing: list[str]) -> list[DocRequest]:
    now = _now()
    out: list[DocRequest] = []
    prev = {r.item: r for r in (parent.requests if parent else [])}
    for item, r in prev.items():
        if item in missing:
            out.append(r)
        elif r.status == "requested":
            out.append(DocRequest(item=item, status="received", requested_at=r.requested_at, received_at=now, pre_disbursal=r.pre_disbursal))
        else:
            out.append(r)
    for item in missing:
        if item not in prev:
            out.append(DocRequest(item=item, requested_at=now, pre_disbursal="before disbursal" in item))
    return out


# ── storage ─────────────────────────────────────────────────────────────────
_SAFE = re.compile(r"[^A-Za-z0-9_-]")


def _store():
    return make_store(settings.runs_dir)


def _rid(run_id: str) -> str:
    return _SAFE.sub("", run_id)


def save_run(run: CaseRun, msg: str = "", files: list[tuple[str, bytes]] | None = None) -> None:
    st = _store()
    run.sales_message = msg or run.sales_message
    st.put(f"runs/{_rid(run.run_id)}.json", json.dumps(run.model_dump(mode="json"), indent=1, ensure_ascii=False).encode("utf-8"))
    for name, data in files or []:
        st.put(f"files/{_rid(run.run_id)}/{Path(name).name}", data)


def load_files(run_id: str) -> list[tuple[str, bytes]]:
    st = _store()
    out = []
    for key in st.list(f"files/{_rid(run_id)}/"):
        data = st.get(key)
        if data is not None:
            out.append((key.rsplit("/", 1)[1], data))
    return out


def _load_json(key: str) -> dict | None:
    raw = _store().get(key)
    if raw is None:
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except ValueError:
        return None


def load_run(run_id: str) -> tuple[CaseRun, str] | None:
    data = _load_json(f"runs/{_rid(run_id)}.json")
    if data is None:
        return None
    run = CaseRun.model_validate(data)
    return run, run.sales_message


def add_documents(run_id: str, new_files: list[tuple[str, bytes]], **kw) -> CaseRun | None:
    """Sales coordinator: merge new uploads into the file (same name replaces) and re-run every hat."""
    loaded = load_run(run_id)
    if not loaded:
        return None
    parent = loaded[0]
    merged = {name: data for name, data in load_files(run_id)}
    for name, data in new_files:
        merged[Path(name).name] = data
    run, _ = run_case(list(merged.items()), parent=parent, **kw)
    return run


def record_human(run_id: str, hd: HumanDecision) -> CaseRun | None:
    loaded = load_run(run_id)
    if not loaded:
        return None
    run, msg = loaded
    hd.at = _now()
    ai = run.decision.recommendation.value
    hd.agrees_with_ai = {
        "approve": ai in ("APPROVE", "APPROVE_WITH_CONDITIONS"),
        "approve_with_conditions": ai in ("APPROVE", "APPROVE_WITH_CONDITIONS"),
        "decline": ai == "DECLINE",
        "return_to_sales": ai == "PENDING_DOCUMENTS",
    }.get(hd.decision)
    run.human.append(hd)
    save_run(run, msg)
    return run


def _all_runs() -> list[dict]:
    out = []
    for key in _store().list("runs/"):
        if key.endswith(".json"):
            d = _load_json(key)
            if d:
                out.append(d)
    return sorted(out, key=lambda d: d.get("run_id", ""), reverse=True)


def list_runs(limit: int = 50, latest_only: bool = True) -> list[dict]:
    rows = []
    for d in _all_runs():
        app = next((x for x in d["documents"] if x["doc_type"] == "loan_application"), None)
        rows.append({
            "run_id": d["run_id"], "created_at": d["created_at"], "parent": d.get("parent_run_id"), "version": d.get("version", 1),
            "borrower": (app or {}).get("fields", {}).get("entity_name", "-"),
            "ai": d["decision"]["recommendation"], "grade": d["decision"].get("grade"),
            "amount": d["decision"].get("recommended_amount") or d["decision"].get("requested_amount"),
            "approver": d["decision"].get("approving_authority"),
            "sources_live": d.get("sources_live", False),
            "pending": sum(1 for r in d.get("requests", []) if r["status"] == "requested" and not r.get("pre_disbursal")),
            "human": d["human"][-1]["decision"] if d.get("human") else None,
            "agrees": d["human"][-1].get("agrees_with_ai") if d.get("human") else None,
        })
    if latest_only:
        superseded = {r["parent"] for r in rows if r["parent"]}
        rows = [r for r in rows if r["run_id"] not in superseded]
    return rows[:limit]


def history(run_id: str) -> list[dict]:
    out, cur = [], run_id
    while cur:
        loaded = load_run(cur)
        if not loaded:
            break
        r = loaded[0]
        out.append({"run_id": r.run_id, "version": r.version, "created_at": r.created_at,
                    "ai": r.decision.recommendation.value, "grade": r.decision.grade})
        cur = r.parent_run_id
    return out


def children(run_id: str) -> str | None:
    """Newest version that descends from run_id, if any."""
    kids: dict[str, str] = {}
    for d in _all_runs():
        if d.get("parent_run_id"):
            kids[d["parent_run_id"]] = d["run_id"]
    latest, cur = None, run_id
    while cur in kids:
        latest = cur = kids[cur]
    return latest


__all__ = ["run_case", "add_documents", "load_run", "save_run", "record_human", "list_runs", "history", "children",
           "STAGE_TITLES"]
