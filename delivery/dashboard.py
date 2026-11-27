"""Build the reports UI as static pages (they also open straight from disk).

    outputs/dashboard.html          every report (one per week), Settings, Run a week
    outputs/runs/<id>/view.html     one report: OpenAI and AWS Bedrock side by side,
                                    tabs Email / Investigation / Trace / Comparison

Data is embedded as JSON (file:// blocks fetch()); emails and charts load by
relative path. FastAPI serves the same files under /outputs/.

Rebuilt automatically after every report; manual rebuild:
    python -m delivery.dashboard
"""
import datetime as dt
import json
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from config import OUTPUT_DIR
from providers import PROVIDERS, describe

_env = Environment(loader=FileSystemLoader(Path(__file__).parent / "templates"), autoescape=False)
FILES = ["email.html", "report.json", "investigation.json", "trace.json", "report.eml"]


def _load(p: Path):
    try:
        return json.loads(p.read_text()) if p.exists() else None
    except json.JSONDecodeError:
        return None


def _provider_data(d: Path, status: dict) -> dict:
    report = _load(d / "report.json")
    out = {"status": status.get("status", "missing"), "error": status.get("error"),
           "summary": status.get("summary"), "report": report}
    if report:
        for f in report.get("findings", []):  # charts: file names only, relative to the provider folder
            f["charts"] = [{"file": Path(c["path"]).name, "tool": c["tool"]} for c in f.get("charts", [])]
        out.update(trace=_load(d / "trace.json") or [], investigation=_load(d / "investigation.json"),
                   files=[f for f in FILES if (d / f).exists()])
    return out


def collect_reports(full: bool = True) -> list[dict]:
    reports = []
    for d in (OUTPUT_DIR / "runs").glob("*"):
        run = _load(d / "run.json")
        if not run:
            continue
        provs = {}
        for p in [p for p in PROVIDERS if p in run.get("providers", {})]:
            pd_ = _provider_data(d / p, run["providers"][p])
            if not full and pd_.get("report"):   # index page: keep it light
                r = pd_["report"]
                pd_ = {**{k: pd_[k] for k in ("status", "error", "summary")},
                       "report": {k: r.get(k) for k in ("provider_label", "model", "guardrail")}
                       | {"findings": [{k: f.get(k) for k in ("group_id", "status", "attempts")}
                                       for f in r.get("findings", [])]}}
            provs[p] = pd_
        reports.append({"id": d.name, "week_start": run.get("week_start"), "status": run.get("status"),
                        "created": run.get("created_at"), "finished": run.get("finished_at"),
                        "error": run.get("error"), "providers": provs})
    return sorted(reports, key=lambda r: (r["week_start"] or "", r["created"] or ""), reverse=True)


def _json(x) -> str:
    return json.dumps(x, default=str).replace("</", "<\\/")  # safe inside <script>


def build_dashboard() -> Path:
    generated = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    config = {p: describe(p) for p in PROVIDERS}
    for r in collect_reports(full=True):
        if any(v.get("report") for v in r["providers"].values()):
            html = _env.get_template("report_view.html.j2").render(data=_json(r), generated=generated)
            (OUTPUT_DIR / "runs" / r["id"] / "view.html").write_text(html)
    html = _env.get_template("dashboard.html.j2").render(
        data=_json(collect_reports(full=False)), config=_json(config), generated=generated)
    out = OUTPUT_DIR / "dashboard.html"
    out.write_text(html)
    return out


if __name__ == "__main__":
    print(build_dashboard())
