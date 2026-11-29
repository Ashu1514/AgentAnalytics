# RavenStack Anomaly Detection Agent

Detects anomalies in RavenStack's weekly SaaS metrics, investigates each one with a
self-critiquing RAG loop (LangGraph), and renders a grounded leadership email
with charts and cited sources. Causes are only stated when a knowledge-base document
supports them; otherwise the finding is marked **"Cause unconfirmed, needs manual investigation"**.

## Setup

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env              # set OPENAI_API_KEY
docker compose up -d              # Qdrant on :6333

python -m database.ravenStackSeed # Kaggle -> RavenStack.db (ravenstack_* raw tables)
python -m pipeline.inject         # raw + synthetic incidents -> work_* tables
python -m pipeline.rollups        # work_* -> weekly_metrics, weekly_breakdowns
python -m rag.indexer             # knowledge_base/ -> Qdrant (incremental; --force to rebuild)
```

## Run

```bash
python -m agent.run 2024-12-09    # CLI: prints each node, writes outputs/emails/<week>_<run>.html
uvicorn api.main:app --reload     # UI at http://localhost:8000, OpenAPI at /docs
```

**Reports dashboard:** open `outputs/dashboard.html` (straight from disk, or at http://localhost:8000/dashboard).
It lists every run. Each run has four tabs: the email, a step-by-step view of each investigation (hypothesis, documents found, critic verdict), a node trace timeline, and the raw JSON files.
Each run's header shows its LLM cost and speed (number of calls, total latency, tokens); the trace shows the same per call.
**↻ Re-run this week** (when opened via the API at http://localhost:8000/dashboard) asks for confirmation, runs the week again with live progress, and replaces the old report once the new run succeeds.
Each week keeps only its latest successful run: re-running a week replaces the old result (pass `--keep-history`, or `keep_history: true` to `POST /runs`, to keep earlier runs for comparison). It rebuilds after every run; to rebuild by hand, run `python -m delivery.dashboard`.

Open `outputs/emails/*.html` in a browser: it is the exact email body, with charts embedded.
Nothing is sent unless `EMAIL_SEND=true` and SMTP settings are in `.env`.

## Sample output

### Leadership email: week of 2024-12-09

The API gateway outage explains the support and usage spikes, and the agent cites the incident doc. No document explains the Enterprise downgrades, so after 3 retrieval attempts the agent marks them "cause unconfirmed" instead of guessing.

<img src="docs/images/email_2024-12-09.png" alt="Weekly anomaly email for 2024-12-09" width="520">

### Leadership email: week of 2024-11-04

A trial-signup spike traced to a paid social campaign. The summary flags the surge as "needs attention" because the campaign doc describes the leads as low quality.

<img src="docs/images/email_2024-11-04.png" alt="Weekly anomaly email for 2024-11-04" width="520">

### Agent trace: the self-critique loop

Node-by-node trace of the 2024-12-09 run. The outage anomalies are confirmed on the first attempt. The downgrade anomaly is retried with refined queries, rejected each time, and recorded as unconfirmed.

<img src="docs/images/agent_trace_2024-12-09.png" alt="Agent trace for 2024-12-09">

## Test weeks (ground truth)

`pipeline/inject.py` adds deliberate incidents to copies of the raw tables (raw tables are never modified):

| Week | Injected incident | Event doc? | Expected agent result |
|---|---|---|---|
| 2024-11-04 | Paid-ads campaign: +30 low-engagement Basic trials | `events/2024-11-04_paid_social_trial_campaign.md` | Confirmed, cites campaign |
| 2024-12-09 | API gateway outage: tickets, escalations, errors | `events/2024-12-10_api_gateway_outage.md` | Confirmed, cites outage |
| 2024-12-09 | 9 Enterprise → Pro downgrades | **none, on purpose** | Unconfirmed after 3 attempts (the outage doc nearby must NOT be blamed) |
| 2024-06-17 | none (natural churn spike) | none | Unconfirmed |
| 2024-12-23 | none (natural downgrade spike) | `events/2024-12-23_year_end_plan_review.md` (dummy doc written to match the data) | Confirmed; must NOT be used to explain the 2024-12-09 downgrades |

All of these behave as expected.

## Architecture

```
pipeline/rollups.py   weekly rollups, as-of join for subscription state (stock vs flow metrics)
pipeline/detector.py  deterministic: |z| >= 3 vs trailing 26 weeks AND >= 15% deviation;
                      also reports last-month and year-ago baselines; groups correlated flags by theme
rag/indexer.py        whole-doc embeddings (text-embedding-3-large), frontmatter -> payload,
                      stable uuid5(slug) ids, sha256 change detection
rag/retriever.py      metadata filter FIRST (business_event: date within ±14 days;
                      seasonal_pattern: matching quarter), then similarity
agent/graph.py        LangGraph: load_data → detect_anomalies → [build_hypothesis → retrieve_context
                      → self_critique ↺ (max 2 retries)] → generate_chart → … → synthesize_report → send_email
agent/nodes.py        node implementations + anti-bluff guards enforced in code
agent/charts.py       matplotlib tools; the LLM picks chart + params via tool call
delivery/email.py     Jinja template → email.html (inline images) + report.eml
api/main.py           FastAPI: /documents, /runs (BackgroundTasks), /runs/{id}, /runs/{id}/report
```

Anti-bluffing is enforced in code, not only in prompts:
- If the critique says `sufficient` but cites no retrieved doc, it is downgraded to insufficient.
- Report citations are filtered to docs the critic accepted.
- An unconfirmed finding's "why" is forced to start with the unconfirmed label, and its citations are emptied.

## Tracing

- **LangSmith:** set `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY` in `.env` to see each run, every node and LLM call, and the retry loop.
- **Local:** without a key, each run still writes `outputs/runs/<id>/trace.json`, and `GET /runs/{id}` shows the live node, anomaly and attempt number.
