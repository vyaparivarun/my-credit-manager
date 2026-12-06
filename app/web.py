"""Web app: upload a file pack, see the agents' report, record the human decision.

Run:  uvicorn app.web:app --reload
"""
from __future__ import annotations

import base64
import os
import secrets
from pathlib import Path

import markdown as md
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from starlette.middleware.base import BaseHTTPMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .config import ROOT, settings
from .models import HumanDecision, Severity
from urllib.parse import quote

from . import uploads as UP
from .orchestrator import _store as case_store
from .orchestrator import STAGE_TITLES, add_documents, children, history, list_runs, load_run, record_human, run_case

MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_FILES = 40
SAMPLES = ROOT / "samples"
TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))

app = FastAPI(title="My Credit Manager", version="0.6")
app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")), name="static")
from .agents.base import inr as _inr  # noqa: E402
TEMPLATES.env.filters["inr"] = _inr

# Test gateway (fictional data over HTTP). Turn OFF in production: MCM_ENABLE_MOCK_GATEWAY=false
if os.getenv("MCM_ENABLE_MOCK_GATEWAY", "true").lower() == "true":
    from .integrations.mock_gateway import router as _mock_router
    app.include_router(_mock_router, prefix="/mock-gateway", include_in_schema=False)


# Login is OFF by default (open demo, test data only).
# To turn it back on: MCM_REQUIRE_LOGIN=true and MCM_BASIC_AUTH="alice:pw1,bob:pw2". Use EFL SSO in production.
def _users() -> dict[str, str]:
    if os.getenv("MCM_REQUIRE_LOGIN", "false").lower() != "true":
        return {}
    raw = os.getenv("MCM_BASIC_AUTH", "")
    return dict(p.split(":", 1) for p in raw.split(",") if ":" in p)


def auth(request: Request) -> str:
    users = _users()
    if not users:
        return "demo"
    h = request.headers.get("authorization", "")
    if h.lower().startswith("basic "):
        try:
            u, _, p = base64.b64decode(h[6:]).decode().partition(":")
            if u in users and secrets.compare_digest(users[u], p):
                return u
        except Exception:
            pass
    raise HTTPException(401, headers={"WWW-Authenticate": 'Basic realm="My Credit Manager"'})


def _samples() -> list[str]:
    return sorted(p.name for p in SAMPLES.iterdir() if p.is_dir() and p.name.startswith("case_")) if SAMPLES.exists() else []


def _stats(runs: list[dict]) -> dict:
    judged = [r for r in runs if r["agrees"] is not None]
    agree = sum(1 for r in judged if r["agrees"])
    return {"runs": len(runs), "judged": len(judged), "agree_pct": round(100 * agree / len(judged)) if judged else None}


@app.get("/health")
def health():
    from .integrations import get_sources
    try:
        src = get_sources()
        sources = {"name": src.name if src else "none", "live": bool(src and src.live)}
    except Exception as e:
        sources = {"error": str(e)}
    from .storage import make_store
    return {"ok": True, "mode": settings.resolved_mode(), "model": settings.gemini_model, "sources": sources,
            "storage": make_store(settings.runs_dir).kind}


# Local testing only: reproduce Vercel's 4.5 MB request-body limit (MCM_SIMULATE_BODY_LIMIT=4500000).
_SIM_LIMIT = int(os.getenv("MCM_SIMULATE_BODY_LIMIT", "0") or 0)
if _SIM_LIMIT:
    class _BodyLimit(BaseHTTPMiddleware):
        async def dispatch(self, request, call_next):
            if int(request.headers.get("content-length") or 0) > _SIM_LIMIT:
                return JSONResponse({"detail": "FUNCTION_PAYLOAD_TOO_LARGE (simulated)"}, status_code=413)
            return await call_next(request)
    app.add_middleware(_BodyLimit)


# ── chunked uploads (see app/uploads.py) ────────────────────────────────────
def _up_error(e: UP.UploadError):
    return JSONResponse({"detail": e.message}, status_code=e.status)


@app.post("/uploads")
def upload_start(user: str = Depends(auth)):
    return {"sid": UP.new_session(), "chunk_bytes": 3_000_000, "max_file_bytes": UP.MAX_FILE_BYTES, "max_files": UP.MAX_FILES}


@app.put("/uploads/{sid}/chunk")
async def upload_chunk(sid: str, request: Request, name: str, i: int, n: int, user: str = Depends(auth)):
    try:
        UP.put_chunk(case_store(), sid, name, i, n, await request.body())
    except UP.UploadError as e:
        return _up_error(e)
    return {"ok": True}


@app.post("/uploads/{sid}/finish")
def upload_finish(sid: str, body: UP.FinishBody, user: str = Depends(auth)):
    try:
        files = UP.assemble(case_store(), sid, body)
    except UP.UploadError as e:
        return _up_error(e)
    if body.parent_run_id:
        new = add_documents(body.parent_run_id, files)
        if not new:
            return JSONResponse({"detail": "Case not found"}, status_code=404)
        run_id = new.run_id
    else:
        run_id = run_case(files)[0].run_id
    return {"run_id": run_id, "url": f"/cases/{run_id}"}


_GEMINI_CHECK: dict = {"at": 0.0, "result": None}


@app.get("/health/gemini")
def health_gemini():
    """Sends Gemini one tiny prompt to confirm the key and model work. Cached 10 minutes to limit cost."""
    import time
    if _GEMINI_CHECK["result"] and time.time() - _GEMINI_CHECK["at"] < 600:
        return {**_GEMINI_CHECK["result"], "cached": True}
    if settings.resolved_mode() != "gemini":
        return {"ok": False, "reason": "Gemini is off (MCM_LLM_MODE / GEMINI_API_KEY)"}
    from . import llm
    t = time.time()
    try:
        out = llm.generate_json('Return exactly this JSON: {"status": "ok"}')
        res = {"ok": out.get("status") == "ok", "model": settings.gemini_model, "ms": int((time.time() - t) * 1000)}
    except Exception as e:
        msg = str(e)
        key = settings.gemini_api_key or ""
        if key:
            msg = msg.replace(key, "***")
        res = {"ok": False, "model": settings.gemini_model, "error": f"{type(e).__name__}: {msg[:300]}"}
    _GEMINI_CHECK.update(at=time.time(), result=res)
    return res


VIEWS = {
    "all": ("All cases", lambda r: True),
    "decide": ("Awaiting credit decision", lambda r: not r["human"] and r["ai"] != "PENDING_DOCUMENTS"),
    "docs": ("Waiting for documents", lambda r: not r["human"] and r["ai"] == "PENDING_DOCUMENTS"),
    "decided": ("Decided", lambda r: bool(r["human"])),
}


@app.get("/", response_class=HTMLResponse)
def home(request: Request, view: str = "all", user: str = Depends(auth)):
    runs = list_runs(limit=200)
    view = view if view in VIEWS else "all"
    counts = {k: sum(1 for r in runs if f(r)) for k, (_, f) in VIEWS.items()}
    shown = [r for r in runs if VIEWS[view][1](r)]
    return TEMPLATES.TemplateResponse(request, "index.html", {
        "samples": _samples(), "runs": shown, "all_runs": runs, "stats": _stats(runs), "mode": settings.resolved_mode(),
        "user": user, "view": view, "views": VIEWS, "counts": counts, "active": "worklist"})


async def _collect(files: list[UploadFile]) -> list[tuple[str, bytes]]:
    if not files or len(files) > MAX_FILES:
        raise HTTPException(400, f"Upload between 1 and {MAX_FILES} files.")
    out = []
    for f in files:
        data = await f.read()
        if len(data) > MAX_FILE_BYTES:
            raise HTTPException(413, f"{f.filename} is larger than 20 MB.")
        name = Path(f.filename or "file").name[:120]
        out.append((name, data))
    return out


@app.post("/cases")
async def create_case(files: list[UploadFile] = File(...), user: str = Depends(auth)):
    run, _ = run_case(await _collect(files))
    return RedirectResponse(f"/cases/{run.run_id}", status_code=303)


@app.post("/cases/sample/{name}")
def sample_case(name: str, user: str = Depends(auth)):
    if name not in _samples():
        raise HTTPException(404, "No such sample")
    files = [(p.name, p.read_bytes()) for p in sorted((SAMPLES / name).iterdir()) if p.is_file()]
    # Samples are in the demo text format, so always read them offline.
    run, _ = run_case(files, mode="offline")
    return RedirectResponse(f"/cases/{run.run_id}", status_code=303)


def _borrower(run) -> str:
    for doc in run.documents:
        if doc.doc_type.value == "loan_application" and doc.fields.get("entity_name"):
            return str(doc.fields["entity_name"])
    return "Unnamed borrower"


SEV_ORDER = [Severity.CRITICAL, Severity.RED, Severity.AMBER, Severity.INFO, Severity.GREEN]


@app.get("/cases/{run_id}", response_class=HTMLResponse)
def view_case(request: Request, run_id: str, user: str = Depends(auth)):
    loaded = load_run(run_id)
    if not loaded:
        raise HTTPException(404, "Case not found")
    run, msg = loaded
    for rep in run.reports:
        rep.findings.sort(key=lambda f: SEV_ORDER.index(f.severity))
    counts = {s.value: sum(1 for r in run.reports for f in r.findings if f.severity == s) for s in Severity}
    stages = [(st, STAGE_TITLES[st], [r for r in run.reports if r.stage == st and (r.findings or r.metrics.get("people_map"))])
              for st in ("before", "during", "after")]
    return TEMPLATES.TemplateResponse(request, "report.html", {
        "run": run, "msg": msg, "counts": counts, "user": user, "stages": stages, "borrower": _borrower(run), "active": "worklist",
        "history": history(run_id), "newer": children(run_id),
        "wa": "https://wa.me/?text=" + quote(msg), "mail": "mailto:?subject=" + quote("Documents needed: loan file") + "&body=" + quote(msg),
        "cam_html": md.markdown(run.cam_markdown, extensions=["tables"]),
    })


@app.post("/cases/{run_id}/documents")
async def add_docs(run_id: str, files: list[UploadFile] = File(...), user: str = Depends(auth)):
    new = add_documents(run_id, await _collect(files))
    if not new:
        raise HTTPException(404, "Case not found")
    return RedirectResponse(f"/cases/{new.run_id}", status_code=303)


@app.get("/cases/{run_id}/sales", response_class=HTMLResponse)
def sales_view(request: Request, run_id: str, user: str = Depends(auth)):
    loaded = load_run(run_id)
    if not loaded:
        raise HTTPException(404, "Case not found")
    run, msg = loaded
    return TEMPLATES.TemplateResponse(request, "sales.html", {
        "run": run, "msg": msg, "user": user, "newer": children(run_id), "borrower": _borrower(run), "active": "worklist",
        "wa": "https://wa.me/?text=" + quote(msg), "mail": "mailto:?subject=" + quote("Documents needed: loan file") + "&body=" + quote(msg)})


@app.get("/cases/{run_id}/cam.md", response_class=PlainTextResponse)
def cam_md(run_id: str, user: str = Depends(auth)):
    loaded = load_run(run_id)
    if not loaded:
        raise HTTPException(404)
    return PlainTextResponse(loaded[0].cam_markdown, headers={"Content-Disposition": f'attachment; filename="CAM-{run_id}.md"'})


@app.post("/cases/{run_id}/decision")
def decide_case(run_id: str, decision: str = Form(...), notes: str = Form(""), user: str = Depends(auth)):
    if decision not in ("approve", "approve_with_conditions", "decline", "return_to_sales"):
        raise HTTPException(400, "Unknown decision")
    loaded = load_run(run_id)
    if not loaded:
        raise HTTPException(404)
    ai = loaded[0].decision.recommendation.value
    agrees = {"approve": ai in ("APPROVE", "APPROVE_WITH_CONDITIONS"), "approve_with_conditions": ai in ("APPROVE", "APPROVE_WITH_CONDITIONS"),
              "decline": ai == "DECLINE", "return_to_sales": ai == "PENDING_DOCUMENTS"}[decision]
    if not agrees and not notes.strip():
        raise HTTPException(400, "A reason is required when your decision differs from the AI recommendation.")
    if not record_human(run_id, HumanDecision(reviewer=user, decision=decision, notes=notes[:4000])):
        raise HTTPException(404)
    return RedirectResponse(f"/cases/{run_id}#decision", status_code=303)


# JSON API for the LOS / other systems ----------------------------------------
@app.post("/api/cases")
async def api_create(files: list[UploadFile] = File(...), user: str = Depends(auth)):
    run, msg = run_case(await _collect(files))
    data = run.model_dump(mode="json")
    data["sales_message"] = msg
    return JSONResponse(data)


@app.get("/api/cases/{run_id}")
def api_get(run_id: str, user: str = Depends(auth)):
    loaded = load_run(run_id)
    if not loaded:
        raise HTTPException(404)
    data = loaded[0].model_dump(mode="json")
    data["sales_message"] = loaded[1]
    return data
