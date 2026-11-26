"""Run the agent for one week: one report, every configured provider in parallel.

    python -m agent.run 2024-12-09                    # OpenAI + Bedrock side by side
    python -m agent.run 2024-11-04 --email            # also send the email (needs EMAIL_SEND + SMTP)
    python -m agent.run 2024-12-09 --keep-history     # don't delete earlier reports of this week
    python -m agent.run 2024-12-09 --provider openai  # only one provider

Layout of one report:

    outputs/runs/<run_id>/
      run.json              status of the report and of each provider (live progress)
      view.html             the side-by-side report page (built by delivery/dashboard.py)
      openai/  bedrock/     per provider: email.html, report.json, trace.json,
                            investigation.json, report.eml, chart PNGs

The providers share nothing at run time except read-only data (SQLite, Qdrant),
so they run in two threads. If one fails (e.g. Bedrock throttling), the other
still produces its report and the report status is "partial".

Tracing: set LANGSMITH_TRACING=true and LANGSMITH_API_KEY in .env and every
node / LLM call / retry shows up in LangSmith, tagged with its provider.
"""
import datetime as dt
import json
import shutil
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from agent.graph import graph
from config import OUTPUT_DIR

RUNS_DIR = OUTPUT_DIR / "runs"


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


# ------------------------------------------------------------------ one provider
def run_pipeline(week_start: str, provider: str, out_dir: Path, run_id: str, send_email: bool = False,
                 on_update: Callable[[dict], None] | None = None) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    init = {"run_id": run_id, "week_start": week_start, "out_dir": str(out_dir),
            "send_email": send_email, "trace": []}
    config = {"recursion_limit": 200, "run_name": f"anomaly-run {week_start} [{provider}]",
              "tags": ["ravenstack", week_start, provider],
              "metadata": {"run_id": run_id, "provider": provider},
              "configurable": {"provider": provider}}   # every node reads its provider from here
    state = init
    for state in graph.stream(init, config=config, stream_mode="values"):
        if on_update:
            on_update(state)
    (out_dir / "trace.json").write_text(json.dumps(state.get("trace", []), indent=2))
    (out_dir / "investigation.json").write_text(json.dumps(_investigation_view(state), indent=2, default=str))
    return state


# ------------------------------------------------------------------ one report = all providers
class _Status:
    """run.json, shared by the provider threads (and read by GET /runs/{id})."""

    def __init__(self, run_dir: Path, base: dict):
        self.path, self.data, self.lock = run_dir / "run.json", base, threading.Lock()
        self.save()

    def save(self):  # atomic: GET /runs/{id} never reads a half-written file
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2, default=str))
        tmp.replace(self.path)

    def update(self, provider: str | None = None, **kw):
        with self.lock:
            (self.data["providers"][provider] if provider else self.data).update(kw)
            self.save()


def run_report(week_start: str, run_id: str | None = None, providers: list[str] | None = None,
               send_email: bool = False, keep_history: bool = False,
               on_event: Callable[[str, dict], None] | None = None) -> dict:
    from providers import PROVIDERS, configured, configured_providers
    providers = providers or configured_providers()
    for p in providers:
        if p not in PROVIDERS:
            raise ValueError(f"unknown provider {p!r}")
        ok, why = configured(p)
        if not ok:
            raise RuntimeError(f"provider {p} is not configured: {why}")
    if not providers:
        raise RuntimeError("no provider is configured")

    run_id = run_id or uuid.uuid4().hex[:12]
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    prev = json.loads((run_dir / "run.json").read_text()) if (run_dir / "run.json").exists() else {}
    status = _Status(run_dir, {
        "id": run_id, "week_start": week_start, "status": "running",
        "created_at": prev.get("created_at") or _now(), "started_at": _now(), "finished_at": None,
        "providers": {p: {"status": "queued", "current_node": None} for p in providers}})

    def one(p: str) -> None:
        status.update(p, status="running", started_at=_now())

        def on_update(state: dict):
            trace = state.get("trace", [])
            last = trace[-1] if trace else {}
            groups = state.get("anomaly_groups") or []
            status.update(p, current_node=last.get("node"), current_anomaly=last.get("anomaly"),
                          attempt=last.get("attempt"), anomalies_total=len(groups),
                          anomalies_done=len(state.get("investigations") or []),
                          recent=[{"node": e["node"], "message": e["message"][:160]} for e in trace[-6:]])
            if on_event and last:
                on_event(p, last)

        try:
            final = run_pipeline(week_start, p, run_dir / p, run_id, send_email, on_update)
            f = final["report"]["findings"]
            status.update(p, status="completed", finished_at=_now(), current_node=None,
                          summary={"findings": len(f), "confirmed": sum(x["status"] == "confirmed" for x in f)})
        except Exception as e:  # one provider failing must not lose the other's report
            status.update(p, status="failed", finished_at=_now(), current_node=None,
                          error=f"{type(e).__name__}: {e}"[:600])

    with ThreadPoolExecutor(max_workers=len(providers)) as pool:
        list(pool.map(one, providers))

    results = [status.data["providers"][p]["status"] for p in providers]
    overall = ("completed" if all(r == "completed" for r in results)
               else "partial" if "completed" in results else "failed")
    if overall != "failed" and not keep_history:
        # Only after a usable report exists, so a failed re-run never wipes the last good one.
        _prune_old_reports(week_start, keep=run_id)
    # Final status first, so the pages are built with it (not with "running") ...
    status.update(status=overall, finished_at=_now(), view_ready=False)
    from delivery.dashboard import build_dashboard
    build_dashboard()
    # ... and only then tell the UI the page exists, so it never navigates to a missing/stale page.
    status.update(view_ready=True)
    return status.data


def _prune_old_reports(week_start: str, keep: str) -> list[str]:
    """Delete earlier reports of the same week (folder + emails/ copies).
    Skips reports still queued/running (e.g. started in parallel from the API)."""
    removed = []
    for d in RUNS_DIR.glob("*"):
        if d.name == keep or not d.is_dir():
            continue
        try:
            meta = json.loads((d / "run.json").read_text())
        except (FileNotFoundError, json.JSONDecodeError):
            continue
        if meta.get("week_start") != week_start or meta.get("status") in ("queued", "running"):
            continue
        shutil.rmtree(d)
        for f in (OUTPUT_DIR / "emails").glob(f"{week_start}_{d.name}_*.html"):
            f.unlink()
        removed.append(d.name)
    return removed


def _investigation_view(state: dict) -> dict:
    """What the agent did per anomaly, without the bulky doc contents."""
    invs = []
    for inv in state.get("investigations", []):
        g = inv["group"]
        invs.append({
            "id": g["id"], "theme": g["theme"], "status": inv["status"],
            "primary": {k: g["primary"][k] for k in ("metric", "label", "value", "direction", "z_score", "baselines")},
            "members": [{k: m[k] for k in ("metric", "label", "value", "direction", "z_score")} for m in g["members"]],
            "attempts": inv["attempts"],
            "supporting_docs": [{"slug": d["slug"], "title": d["title"], "date": d.get("date")}
                                for d in inv["supporting_docs"]],
            "charts": [{"file": c["path"].split("/")[-1], "tool": c["tool"], "args": c["args"]} for c in inv["charts"]],
        })
    return {"week_start": state["week_start"], "run_id": state["run_id"],
            "provider": state.get("report", {}).get("provider"), "model": state.get("report", {}).get("model"),
            "anomalies_detected": len(state.get("all_anomalies", [])), "investigations": invs}


if __name__ == "__main__":
    args = sys.argv[1:]
    skip = {args.index("--provider") + 1} if "--provider" in args else set()
    wk = next((a for i, a in enumerate(args) if not a.startswith("--") and i not in skip), "2024-12-09")
    only = [args[args.index("--provider") + 1]] if "--provider" in args else None
    _print_lock = threading.Lock()

    def show(p, e):
        tag = f"[{e.get('anomaly', '')} #{e.get('attempt', '')}]" if e.get("anomaly") else ""
        with _print_lock:
            print(f"{p:>8} {e['node']:>18} {tag} {e['message'][:160]}")

    res = run_report(wk, providers=only, send_email="--email" in args,
                     keep_history="--keep-history" in args, on_event=show)
    print(f"\nReport {res['id']}: {res['status']}")
    for p, s in res["providers"].items():
        print(f"  {p:>8}: {s['status']}" + (f"  {s.get('summary')}" if s.get("summary") else f"  {s.get('error', '')}"))
    print("Open:", RUNS_DIR / res["id"] / "view.html")
