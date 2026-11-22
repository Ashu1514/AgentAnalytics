"""Build outputs/dashboard.html: one page listing every run with its email,
investigation steps, node trace and raw files.

All run data is embedded as JSON so the page works when opened straight from
disk (file:// blocks fetch()). Emails and charts are loaded by relative path
(runs/<id>/...), so the dashboard must stay in outputs/. FastAPI serves the
same file at /outputs/dashboard.html.

Rebuilt automatically after every run; manual rebuild:
    python -m delivery.dashboard
"""
import datetime as dt
import json
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from config import OUTPUT_DIR

_env = Environment(loader=FileSystemLoader(Path(__file__).parent / "templates"), autoescape=False)
FILES = ["email.html", "report.json", "investigation.json", "trace.json", "report.eml"]


def _load(p: Path):
    try:
        return json.loads(p.read_text()) if p.exists() else None
    except json.JSONDecodeError:
        return None


def collect_runs() -> list[dict]:
    runs = []
    for d in (OUTPUT_DIR / "runs").glob("*"):
        report = _load(d / "report.json")
        if not report:
            continue  # failed/in-progress/legacy run without a report
        created = dt.datetime.fromtimestamp((d / "report.json").stat().st_mtime)
        for f in report.get("findings", []):          # charts: keep file names only (relative paths)
            f["charts"] = [{"file": Path(c["path"]).name, "tool": c["tool"]} for c in f.get("charts", [])]
        runs.append({
            "id": d.name,
            "week_start": report.get("week_start"),
            "created": created.isoformat(timespec="seconds"),
            "report": report,
            "trace": _load(d / "trace.json") or [],
            "investigation": _load(d / "investigation.json"),
            "files": [f for f in FILES if (d / f).exists()],
        })
    return sorted(runs, key=lambda r: r["created"], reverse=True)


def build_dashboard() -> Path:
    runs = collect_runs()
    data = json.dumps(runs, default=str).replace("</", "<\\/")  # safe inside <script>
    html = _env.get_template("dashboard.html.j2").render(
        data=data, generated=dt.datetime.now().strftime("%Y-%m-%d %H:%M"))
    out = OUTPUT_DIR / "dashboard.html"
    out.write_text(html)
    return out


if __name__ == "__main__":
    print(build_dashboard())
