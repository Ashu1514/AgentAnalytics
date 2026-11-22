"""FastAPI backend.

    uvicorn api.main:app --reload       ->  http://localhost:8000  (UI)  /docs (OpenAPI)

Async job pattern: POST /runs returns a run id immediately; the graph runs in
a BackgroundTask (fine for a POC; a real deployment would use a job queue).
Run state is kept in memory AND mirrored to outputs/runs/<id>/run.json, so
GET /runs/{id} still works after a server restart.
"""
import datetime as dt
import json
import threading
import uuid
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from config import KNOWLEDGE_BASE, OUTPUT_DIR
from database.ragMetadata import saveHash
from pipeline.detector import load_weekly
from rag.indexer import list_documents, parse_markdown, slug_for, sync, upsert_document

app = FastAPI(title="RavenStack Anomaly Agent")
RUNS_DIR = OUTPUT_DIR / "runs"
_runs: dict[str, dict] = {}
_lock = threading.Lock()


def _now():
    return dt.datetime.now().isoformat(timespec="seconds")


def _save(run: dict) -> None:
    with _lock:
        _runs[run["id"]] = run
        d = RUNS_DIR / run["id"]
        d.mkdir(parents=True, exist_ok=True)
        (d / "run.json").write_text(json.dumps(run, indent=2, default=str))


def _get(run_id: str) -> dict:
    if run_id in _runs:
        return _runs[run_id]
    f = RUNS_DIR / run_id / "run.json"
    if f.exists():
        return json.loads(f.read_text())
    raise HTTPException(404, f"run {run_id} not found")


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
        upsert_document(doc)
        saveHash(filePath=path, hash=doc.metadata["fileHash"])
        results.append({"slug": doc.metadata["slug"], "doc_type": doc.metadata["doc_type"],
                        "title": doc.metadata["title"]})
    return {"indexed": results}


@app.get("/documents")
def get_documents():
    return [{k: m.get(k) for k in ("slug", "title", "doc_type", "date", "season", "related_fields")}
            for m in list_documents()]


@app.post("/documents/sync")
def sync_documents(force: bool = False):
    """Re-index knowledge_base/ from disk (incremental unless force=true)."""
    return sync(force=force)


# ------------------------------------------------------------------ runs
class RunRequest(BaseModel):
    week_start: str = "2024-12-09"
    send_email: bool = False
    keep_history: bool = False  # default: a successful run replaces earlier runs of the same week


def _execute(run_id: str, req: RunRequest) -> None:
    from agent.run import run_pipeline  # heavy import, keep API startup fast
    run = _get(run_id)
    run.update(status="running", started_at=_now())
    _save(run)

    def on_update(state: dict):
        trace = state.get("trace", [])
        last = trace[-1] if trace else {}
        groups = state.get("anomaly_groups") or []
        run.update(current_node=last.get("node"), current_anomaly=last.get("anomaly"),
                   attempt=last.get("attempt"), anomalies_total=len(groups),
                   anomalies_done=len(state.get("investigations") or []), trace=trace)
        _save(run)

    try:
        final = run_pipeline(req.week_start, run_id=run_id, send_email=req.send_email,
                             on_update=on_update, keep_history=req.keep_history)
        with _lock:  # forget pruned runs held in memory
            for rid in [k for k, v in _runs.items() if k != run_id and v.get("week_start") == req.week_start
                        and v.get("status") not in ("queued", "running") and not (RUNS_DIR / k).exists()]:
                del _runs[rid]
        run.update(status="completed", finished_at=_now(), current_node=None,
                   email=final.get("email"),
                   summary={"findings": len(final["report"]["findings"]),
                            "confirmed": sum(f["status"] == "confirmed" for f in final["report"]["findings"])})
    except Exception as e:
        run.update(status="failed", finished_at=_now(), error=f"{type(e).__name__}: {e}")
    _save(run)


@app.post("/runs", status_code=202)
def create_run(req: RunRequest, background: BackgroundTasks):
    if req.week_start not in set(load_weekly().week_start):
        raise HTTPException(422, f"week_start {req.week_start} is not a Monday in the rollup range")
    run_id = uuid.uuid4().hex[:12]
    _save({"id": run_id, "week_start": req.week_start, "status": "queued", "created_at": _now(), "trace": []})
    background.add_task(_execute, run_id, req)
    return {"id": run_id, "status": "queued", "poll": f"/runs/{run_id}"}


@app.get("/runs")
def list_runs():
    ids = {p.name for p in RUNS_DIR.glob("*") if (p / "run.json").exists()} | set(_runs)
    runs = [_get(i) for i in ids]
    return sorted(({k: r.get(k) for k in ("id", "week_start", "status", "created_at", "summary")} for r in runs),
                  key=lambda r: r["created_at"] or "", reverse=True)


@app.get("/runs/{run_id}")
def get_run(run_id: str):
    return _get(run_id)


@app.get("/runs/{run_id}/report")
def get_report(run_id: str, format: str = "html"):
    run = _get(run_id)
    if run["status"] != "completed":
        raise HTTPException(409, f"run is {run['status']}")
    d = RUNS_DIR / run_id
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
    return FileResponse(Path(__file__).parent / "static" / "index.html")
