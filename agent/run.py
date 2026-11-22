"""Run the agent for one week.

    python -m agent.run 2024-12-09            # run + email (dry run if SMTP unset)
    python -m agent.run 2024-11-04 --no-email
    python -m agent.run 2024-12-09 --keep-history   # don't delete earlier runs of this week

Tracing: set LANGSMITH_TRACING=true and LANGSMITH_API_KEY in .env and every
node / LLM call / retry shows up as a nested trace in LangSmith. Independently,
each run writes its own node-level trace to outputs/runs/<id>/trace.json.
"""
import json
import sys
import uuid
from typing import Callable

from agent.graph import graph
from config import OUTPUT_DIR


def run_pipeline(week_start: str, run_id: str | None = None, send_email: bool = True,
                 on_update: Callable[[dict], None] | None = None, keep_history: bool = False) -> dict:
    run_id = run_id or uuid.uuid4().hex[:12]
    out_dir = OUTPUT_DIR / "runs" / run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    init = {"run_id": run_id, "week_start": week_start, "out_dir": str(out_dir),
            "send_email": send_email, "trace": []}
    config = {"recursion_limit": 200, "run_name": f"anomaly-run {week_start}",
              "tags": ["ravenstack", week_start], "metadata": {"run_id": run_id}}
    state = init
    for state in graph.stream(init, config=config, stream_mode="values"):
        if on_update:
            on_update(state)
    (out_dir / "trace.json").write_text(json.dumps(state.get("trace", []), indent=2))
    (out_dir / "investigation.json").write_text(json.dumps(_investigation_view(state), indent=2, default=str))
    if not keep_history:
        # Only reached when the run succeeded, so a failed re-run never wipes the last good report.
        _prune_old_runs(week_start, keep=run_id)
    from delivery.dashboard import build_dashboard
    build_dashboard()
    return state


def _prune_old_runs(week_start: str, keep: str) -> list[str]:
    """Delete earlier runs of the same week (folder + emails/ copy).
    Skips runs still queued/running (e.g. started in parallel from the API)."""
    import shutil
    removed = []
    for d in (OUTPUT_DIR / "runs").glob("*"):
        if d.name == keep or not d.is_dir():
            continue
        meta = {}
        for f in ("report.json", "run.json"):
            if (d / f).exists():
                try:
                    meta.update(json.loads((d / f).read_text()))
                except json.JSONDecodeError:
                    pass
        if meta.get("week_start") != week_start or meta.get("status") in ("queued", "running"):
            continue
        shutil.rmtree(d)
        (OUTPUT_DIR / "emails" / f"{week_start}_{d.name}.html").unlink(missing_ok=True)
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
            "anomalies_detected": len(state.get("all_anomalies", [])), "investigations": invs}


if __name__ == "__main__":
    wk = next((a for a in sys.argv[1:] if not a.startswith("--")), "2024-12-09")

    def show(s):
        if s.get("trace"):
            e = s["trace"][-1]
            tag = f"[{e.get('anomaly', '')} #{e.get('attempt', '')}]" if e.get("anomaly") else ""
            print(f"{e['node']:>18} {tag} {e['message']}")

    final = run_pipeline(wk, send_email="--no-email" not in sys.argv, on_update=show,
                         keep_history="--keep-history" in sys.argv)
    print("\nReport:", final["out_dir"] + "/report.html")
    print("Email:", final["email"]["status"])
