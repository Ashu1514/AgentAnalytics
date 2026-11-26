"""FastAPI backend.

    uvicorn api.main:app --reload       ->  http://localhost:8000  (UI)  /docs (OpenAPI)

Async job pattern: POST /runs returns a run id immediately; the report runs in
a BackgroundTask (fine for a POC; a real deployment would use a job queue).
One report runs every configured provider (OpenAI, AWS Bedrock) in parallel.
Its status lives in outputs/runs/<id>/run.json, written by agent/run.py, so
GET /runs/{id} shows live per-provider progress and survives a server restart.
"""
import datetime as dt
import json
import time
import uuid
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from config import KNOWLEDGE_BASE, OUTPUT_DIR
from pipeline.detector import load_weekly
from providers import PROVIDERS, configured_providers, describe, health
from rag.indexer import list_documents, parse_markdown, slug_for, sync, upsert_document

app = FastAPI(title="RavenStack Anomaly Agent")
RUNS_DIR = OUTPUT_DIR / "runs"


def _now():
    return dt.datetime.now().isoformat(timespec="seconds")


# ------------------------------------------------------------------ documents
@app.post("/documents")
async def upload_documents(files: list[UploadFile]):
    """Upload markdown docs. Frontmatter is validated; metric_glossary goes to
    knowledge_base/metrics/, everything else to events/. Same filename =
    same slug = same point id, so re-upload replaces instead of duplicating."""
    results = []
    for f in files:
        if not f.filename.endswith(".md"):
            raise HTTPException(400, f"{f.filename}: only .md files are accepted")
        text = (await f.read()).decode("utf-8")
        folder = "metrics" if "doc_type: metric_glossary" in text else "events"
        path = KNOWLEDGE_BASE / folder / Path(f.filename).name
        try:
            doc = parse_markdown(text, slug_for(path))
        except ValueError as e:
            raise HTTPException(422, str(e))
        path.write_text(text, encoding="utf-8")
        providers = upsert_document(doc, path=path)   # embedded into every configured provider's collection
        results.append({"slug": doc.metadata["slug"], "doc_type": doc.metadata["doc_type"],
                        "title": doc.metadata["title"], "providers": providers})
    return {"indexed": results}


@app.get("/documents")
def get_documents(provider: str = "openai"):
    """Documents in a provider's collection (default: the active provider)."""
    return [{k: m.get(k) for k in ("slug", "title", "doc_type", "date", "season", "related_fields")}
            for m in list_documents(provider)]


@app.post("/documents/sync")
def sync_documents(force: bool = False, provider: str | None = None):
    """Re-index knowledge_base/ from disk into each configured provider (incremental unless force=true)."""
    return sync(force=force, providers=[provider] if provider else None)


# ------------------------------------------------------------------ settings (read-only)
@app.get("/settings")
def get_settings():
    """Both provider configurations. Read-only: every report runs all configured providers."""
    return {"providers": {p: describe(p) for p in PROVIDERS}}


@app.get("/providers/{provider}/health")
def provider_health(provider: str):
    """Live check (one tiny embedding + chat call, plus the guardrail on Bedrock)."""
    if provider not in PROVIDERS:
        raise HTTPException(404, f"unknown provider {provider}")
    return health(provider)


# ------------------------------------------------------------------ runs
class RunRequest(BaseModel):
    week_start: str = "2024-12-09"
    send_email: bool = False
    keep_history: bool = False             # default: a successful report replaces earlier ones of the same week
    providers: list[str] | None = None     # default: every configured provider, in parallel


def _read_run(run_id: str) -> dict:
    f = RUNS_DIR / run_id / "run.json"
    if not f.exists():
        raise HTTPException(404, f"run {run_id} not found")
    for _ in range(3):  # the run thread may be mid-write
        try:
            return json.loads(f.read_text())
        except json.JSONDecodeError:
            time.sleep(0.05)
    raise HTTPException(503, "run status is being written, retry")


def _execute(run_id: str, req: RunRequest) -> None:
    from agent.run import run_report  # heavy import, keep API startup fast
    try:
        run_report(req.week_start, run_id=run_id, providers=req.providers,
                   send_email=req.send_email, keep_history=req.keep_history)
    except Exception as e:
        d = _read_run(run_id)
        d.update(status="failed", error=f"{type(e).__name__}: {e}"[:600])
        (RUNS_DIR / run_id / "run.json").write_text(json.dumps(d, indent=2))


@app.post("/runs", status_code=202)
def create_run(req: RunRequest, background: BackgroundTasks):
    """Start one report for a week: every configured provider runs in parallel."""
    if req.week_start not in set(load_weekly().week_start):
        raise HTTPException(422, f"week_start {req.week_start} is not a Monday in the rollup range")
    providers = req.providers or configured_providers()
    bad = [p for p in providers if p not in configured_providers()]
    if bad or not providers:
        raise HTTPException(422, f"not configured: {bad or 'no provider'}")
    req.providers = providers
    run_id = uuid.uuid4().hex[:12]
    d = RUNS_DIR / run_id
    d.mkdir(parents=True, exist_ok=True)
    (d / "run.json").write_text(json.dumps({
        "id": run_id, "week_start": req.week_start, "status": "queued", "created_at": _now(),
        "providers": {p: {"status": "queued"} for p in providers}}, indent=2))
    background.add_task(_execute, run_id, req)
    return {"id": run_id, "status": "queued", "providers": providers, "poll": f"/runs/{run_id}"}


@app.get("/runs")
def list_runs():
    runs = [_read_run(p.name) for p in RUNS_DIR.glob("*") if (p / "run.json").exists()]
    return sorted(({k: r.get(k) for k in ("id", "week_start", "status", "created_at")}
                   | {"providers": {p: {k: v.get(k) for k in ("status", "summary", "error")}
                                    for p, v in r.get("providers", {}).items()}} for r in runs),
                  key=lambda r: r["created_at"] or "", reverse=True)


@app.get("/runs/{run_id}")
def get_run(run_id: str):
    return _read_run(run_id)


@app.get("/runs/{run_id}/report")
def get_report(run_id: str, provider: str = "openai", format: str = "html"):
    d = RUNS_DIR / run_id / provider
    if not (d / "report.json").exists():
        raise HTTPException(409, f"no {provider} report for run {run_id} (status: {_read_run(run_id)['status']})")
    if format == "json":
        return JSONResponse(json.loads((d / "report.json").read_text()))
    return HTMLResponse((d / "email.html").read_text())


@app.get("/weeks")
def weeks():
    return list(load_weekly().week_start)[::-1]


@app.get("/dashboard", include_in_schema=False)
def dashboard():
    from delivery.dashboard import build_dashboard
    build_dashboard()  # always fresh
    return RedirectResponse("/outputs/dashboard.html")


app.mount("/outputs", StaticFiles(directory=OUTPUT_DIR), name="outputs")


@app.get("/", include_in_schema=False)
def ui():
    return RedirectResponse("/dashboard")
