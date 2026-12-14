# Weekly Anomaly Detection Agent

An AI agent that reviews a SaaS company's weekly metrics, finds what moved unusually, investigates **why** with a self-critiquing RAG loop (LangGraph), and writes a leadership email with charts and cited sources.

If the evidence is not good enough, it says so. A cause is stated only when a knowledge-base document supports it; otherwise the finding is marked **"Cause unconfirmed, needs manual investigation"**.

<img src="docs/images/email_2024-12-09.png" alt="Weekly anomaly email for the week of 2024-12-09" width="460">

---

## The problem

Dashboards full of metrics don't get reviewed every week. Anomalies go unnoticed until they become problems, and when someone does notice, a chart only says *"MRR is down 8%"*. Leadership needs to know **why** it moved, **what changed**, and **where that explanation comes from**.

## How this solves it

| Step | What happens | LLM? |
|---|---|---|
| 1. Rollups | Raw tables → weekly metrics, with point-in-time (as-of) joins for subscription state | No |
| 2. Detection | Each metric vs trailing 26 weeks, last month and year ago (z-score + % deviation); correlated flags grouped by theme | No |
| 3. Investigation | Per anomaly group: hypothesis → metadata-filtered retrieval → self-critique → retry with a refined query (max 2 retries) | Yes |
| 4. Charts | The agent picks a chart and its parameters through a tool call; code draws it with matplotlib | Tool call |
| 5. Report | Grounded summary with citations, rendered as an HTML email, plus a dashboard with the full trace | Yes |

<img src="docs/images/architecture_system.svg" alt="High-level architecture: knowledge base indexing, weekly run, LangGraph agent and delivery">

## Deterministic layers

The LLM explains anomalies. It never decides what an anomaly is, and it never gets the last word on what it cites.

- **Detection is pure statistics.** A metric is flagged only if `|z| ≥ 3` vs the trailing 26 weeks **and** the deviation is ≥ 15%. Same input, same flags, every time.
- **Rollups use as-of joins.** Subscriptions are a state-change history, so "active in week N" is `start_date <= week_end AND (end_date IS NULL OR end_date >= week_start)`, not "latest row per account".
- **Retrieval filters before it ranks.** `business_event` docs must fall within ±14 days of the anomaly week and `seasonal_pattern` docs must match the quarter. Only then is similarity used (top-k per type: 3 / 2 / 3).
- **Hard caps.** Max 2 retries per anomaly, max 5 anomaly groups per run, graph recursion limit, structured (Pydantic) outputs with one retry on unparseable model output.
- **Charts are code.** The model only chooses from typed tool schemas (metric names are an enum). File paths and the week are injected by the graph, not by the model.

## Guardrails: the agent is not allowed to bluff

These are enforced **in code**, not only in prompts (`agent/nodes.py`):

1. **A separate critic step.** `self_critique` returns structured output (`sufficient`, `confidence`, `reasoning`, `refined_query`, `supporting_doc_slugs`) and judges whether the retrieved context actually explains the anomaly. Glossary docs alone are never sufficient.
2. **No citation, no confirmation.** If the critic says `sufficient` but cites no retrieved document, the code downgrades it to insufficient.
3. **Citations are allow-listed.** The final report can only cite documents the critic accepted for that anomaly.
4. **Honest fallback.** After the retries, an unconfirmed finding's "why" is forced to start with the unconfirmed label, and its citations are removed.
5. **Date-aware grounding.** An event doc outside the anomaly's time window can't be retrieved, so a nearby but unrelated incident can't be blamed.

The [`aws-bedrock`](../../tree/aws-bedrock) branch adds a managed second check: **Amazon Bedrock Guardrails** contextual grounding (grounding ≥ 0.6, relevance ≥ 0.5) on every finding, with both providers running side by side.

## Security considerations

| Concern | How it is handled |
|---|---|
| API keys and SMTP credentials | Only in `.env` (git-ignored). `.env.example` has empty placeholders. Nothing secret is logged or written to run outputs. |
| Accidental emails | Sending is **off by default**. Runs only render `outputs/emails/*.html` unless `EMAIL_SEND=true` and SMTP settings are present. |
| HTML injection from LLM text | The email template uses Jinja autoescaping. The dashboard embeds run data as JSON with `</` escaped and HTML-escapes every value before rendering it. Model output is always shown as text. |
| File upload (`POST /documents`) | Only `.md` files; the filename is reduced to its base name (no path traversal); frontmatter is validated against the schema and rejected with `422` if invalid. |
| Run input | `week_start` must be a Monday inside the rollup range, otherwise `422`. |
| Source data integrity | Synthetic incidents are injected into copies (`work_*` tables); the raw dataset tables are never modified. |
| Cost runaway | Retry cap, anomaly cap and recursion limit bound the number of LLM calls per run (a typical run: ~7 calls, ~12 s, ~19k tokens, shown per call in the dashboard). |

**Not production-hardened (by design, this is a POC):** the API has no authentication, so run it locally only. Documents uploaded to the knowledge base become grounding for the agent, so uploads must come from trusted authors.

## Evaluation

An agent you can't test is a demo. `pipeline/inject.py` injects incidents with **known causes** into copies of the data, so every run can be checked against ground truth:

| Week | Injected incident | Event doc? | Expected result |
|---|---|---|---|
| 2024-11-04 | Paid-ads campaign: +30 low-engagement Basic trials | `events/2024-11-04_paid_social_trial_campaign.md` | Confirmed, cites the campaign |
| 2024-12-09 | API gateway outage: tickets, escalations, errors | `events/2024-12-10_api_gateway_outage.md` | Confirmed, cites the outage |
| 2024-12-09 | 9 Enterprise → Pro downgrades | **none, on purpose** | Unconfirmed after 3 attempts; the nearby outage doc must **not** be blamed |
| 2024-06-17 | none (natural churn spike) | none | Unconfirmed |
| 2024-12-23 | none (natural downgrade spike) | `events/2024-12-23_year_end_plan_review.md` | Confirmed; must **not** explain the 2024-12-09 downgrades |

All five behave as expected. The negative cases matter most: they test that the agent says "I don't know" instead of using the closest-sounding document.

What to check on each run: the right anomalies are flagged (deterministic), the right document is cited, unconfirmed cases stay unconfirmed, and LLM calls, latency and tokens stay within budget (per-call numbers are in the trace).

## Sample output

**Week of 2024-12-09.** The API gateway outage explains the support and usage spikes, and the agent cites the incident doc. No document explains the downgrades, so after 3 retrieval attempts the agent marks them unconfirmed instead of guessing. Per-group images: [`docs/images/email_2024-12-09_groups/`](docs/images/email_2024-12-09_groups).

**Week of 2024-11-04.** A trial-signup spike traced to a paid social campaign, flagged "needs attention" because the campaign doc describes the leads as low quality.

<img src="docs/images/email_2024-11-04.png" alt="Weekly anomaly email for 2024-11-04" width="460">

**Agent trace.** The outage anomalies are confirmed on the first attempt; the downgrade anomaly is retried with refined queries, rejected each time, and recorded as unconfirmed.

<img src="docs/images/agent_trace_2024-12-09.png" alt="Agent trace for 2024-12-09">

## Setup

Requirements: Python 3.11+, Docker, an OpenAI API key.

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env              # set OPENAI_API_KEY
docker compose up -d              # Qdrant on :6333

python -m database.ravenStackSeed # Kaggle dataset -> RavenStack.db (raw tables)
python -m pipeline.inject         # raw + synthetic incidents -> work_* tables
python -m pipeline.rollups        # work_* -> weekly_metrics, weekly_breakdowns
python -m rag.indexer             # knowledge_base/ -> Qdrant (incremental; --force to rebuild)
```

## Run

```bash
python -m agent.run 2024-12-09    # CLI: prints each node, writes outputs/emails/<week>_<run>.html
uvicorn api.main:app --reload     # UI at http://localhost:8000, OpenAPI docs at /docs
```

- **Dashboard:** http://localhost:8000/dashboard (or `outputs/dashboard.html` from disk). Each run has four tabs: the email, each investigation step by step (hypothesis, documents found, critic verdict), a node trace timeline, and the raw JSON.
- **Re-run this week** (via the API dashboard) asks for confirmation, shows live progress, and replaces the old report once the new run succeeds. Pass `--keep-history` (or `keep_history: true` to `POST /runs`) to keep earlier runs.
- **Email:** nothing is sent unless `EMAIL_SEND=true` and SMTP settings are in `.env`.

| Endpoint | Purpose |
|---|---|
| `POST /documents` | Upload markdown docs: validate frontmatter, embed, upsert (stable id per file, so re-upload replaces) |
| `GET /documents` | List indexed docs with metadata |
| `POST /runs` | Start a run, returns a job id immediately (`BackgroundTasks`) |
| `GET /runs/{id}` | Status with the current node, anomaly and attempt number |
| `GET /runs/{id}/report` | The generated report |

## Architecture

<img src="docs/images/architecture_agent.svg" alt="LangGraph agent flowchart" width="520">

Colours: blue = deterministic code, orange = LLM call, green = retrieval, purple = tool call, yellow = conditional edge. Interactive version: [`docs/architecture.html`](docs/architecture.html).

```
pipeline/rollups.py   weekly rollups, as-of join for subscription state (stock vs flow metrics)
pipeline/detector.py  deterministic detection vs 3 baselines; groups correlated flags by theme
pipeline/inject.py    synthetic incidents with known causes (ground truth for evaluation)
rag/indexer.py        whole-doc embeddings (text-embedding-3-large), frontmatter -> payload,
                      stable uuid5(slug) ids, sha256 change detection
rag/retriever.py      metadata filter FIRST, then similarity
agent/graph.py        LangGraph state graph with the self-critique loop
agent/nodes.py        node implementations + anti-bluff guards enforced in code
agent/charts.py       matplotlib chart tools the LLM calls
delivery/             Jinja email template (inline images) + reports dashboard
api/main.py           FastAPI: documents, async runs, status, reports
knowledge_base/       metrics/ (glossary) and events/ (seasonal patterns, dated business events)
```

Knowledge-base docs are indexed whole (each file is one idea) with YAML frontmatter: `doc_type`, `title`, `related_fields`, and `date` or `season`. See [`knowledge_base/events/README.md`](knowledge_base/events/README.md).

## Tracing

- **LangSmith:** set `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY` in `.env` to see every node, LLM call and retry.
- **Local:** each run writes `outputs/runs/<id>/trace.json` with per-call latency and tokens, shown in the dashboard.

## Branches

- `main`: OpenAI version (this README).
- `aws-bedrock`: adds Amazon Bedrock (Nova 2 Lite, Titan embeddings) as a second provider with Bedrock Guardrails, both providers run in parallel per report with side-by-side comparison pages. It was tested end to end, then paused because of AWS account restrictions on Bedrock access.

## Next steps

- LangGraph `Send` fan-out to investigate anomaly groups in parallel
- A real job queue instead of `BackgroundTasks`
- API authentication and a review step for uploaded knowledge-base docs

## Dataset

[RavenStack synthetic SaaS dataset](https://www.kaggle.com/datasets/rivalytics/saas-subscription-and-churn-analytics-dataset) by River @ Rivalytics: fully synthetic, no PII, MIT-like license, credit required. Five tables (accounts, subscriptions, feature usage, support tickets, churn events), Jan 2023 to Dec 2024. Dataset notes: [`RavenStackReadme.md`](RavenStackReadme.md).
