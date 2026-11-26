"""Render the report as the leadership email.

By default nothing is sent. Each provider's run writes, in outputs/runs/<run_id>/<provider>/:
  email.html   the exact email body, charts embedded as base64, so it is fully
               self-contained and opens in any browser for review
  report.json  structured report (findings, status, citations, charts)
  report.eml   the real MIME message (images as cid: attachments, which is how
               mail clients need them) for when SMTP is turned on
and a browsable copy at outputs/emails/<week>_<run_id>_<provider>.html.

To actually send later: set EMAIL_SEND=true plus SMTP_HOST/SMTP_USER/
SMTP_PASSWORD/EMAIL_TO in .env. No code change needed.
"""
import base64
import json
import os
import smtplib
from email.message import EmailMessage
from email.utils import make_msgid
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from config import EMAIL_FROM, EMAIL_TO, OUTPUT_DIR, SMTP_HOST, SMTP_PASSWORD, SMTP_PORT, SMTP_USER

EMAIL_SEND = os.getenv("EMAIL_SEND", "false").lower() == "true"

_env = Environment(loader=FileSystemLoader(Path(__file__).parent / "templates"),
                   autoescape=select_autoescape(["html", "j2"]))


def subject(report: dict) -> str:
    n = len(report["findings"])
    return f"RavenStack weekly anomalies, week of {report['week_start']}: {n} finding{'s' if n != 1 else ''}"


def render(report: dict, img_src) -> str:
    n_conf = sum(f["status"] == "confirmed" for f in report["findings"])
    return _env.get_template("report.html.j2").render(
        report=report, img_src=img_src, subject=subject(report), n_confirmed=n_conf,
        n_unconfirmed=len(report["findings"]) - n_conf,
        email_from=EMAIL_FROM, email_to=", ".join(EMAIL_TO) or "leadership@ravenstack.local")


def _data_uri(path: str) -> str:
    return "data:image/png;base64," + base64.b64encode(Path(path).read_bytes()).decode()


def build_message(report: dict) -> EmailMessage:
    cids = {}

    def cid_for(path):
        cids.setdefault(path, make_msgid(domain="ravenstack.local"))
        return f"cid:{cids[path][1:-1]}"

    html = render(report, cid_for)
    msg = EmailMessage()
    msg["Subject"] = subject(report)
    msg["From"] = EMAIL_FROM
    msg["To"] = ", ".join(EMAIL_TO) or "leadership@ravenstack.local"
    msg.set_content(report["executive_summary"] + "\n\n" + "\n\n".join(
        f"- {f['headline']}\n  Why: {f['why']}" for f in report["findings"]))
    msg.add_alternative(html, subtype="html")
    html_part = msg.get_payload()[1]
    for path, cid in cids.items():
        html_part.add_related(Path(path).read_bytes(), "image", "png", cid=cid)
    return msg


def deliver(report: dict, out_dir: Path, send: bool = True) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "report.json").write_text(json.dumps(report, indent=2, default=str))
    html = render(report, _data_uri)
    (out_dir / "email.html").write_text(html)
    emails_dir = OUTPUT_DIR / "emails"
    emails_dir.mkdir(exist_ok=True)
    # out_dir is outputs/runs/<run_id>/<provider>
    browsable = emails_dir / f"{report['week_start']}_{out_dir.parent.name}_{out_dir.name}.html"
    browsable.write_text(html)
    (out_dir / "report.eml").write_bytes(bytes(build_message(report)))

    result = {"email_html": str(out_dir / "email.html"), "browsable_copy": str(browsable)}
    if not (send and EMAIL_SEND):
        return {**result, "status": f"rendered only (no send): {browsable}"}
    if not (SMTP_HOST and EMAIL_TO):
        return {**result, "status": "EMAIL_SEND=true but SMTP_HOST/EMAIL_TO missing; rendered only"}
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as s:
        s.starttls()
        if SMTP_USER:
            s.login(SMTP_USER, SMTP_PASSWORD)
        s.send_message(build_message(report))
    return {**result, "status": f"sent to {len(EMAIL_TO)} recipient(s)"}
