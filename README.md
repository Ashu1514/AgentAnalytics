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
python -m agent.run 2024-12-09    # one report: OpenAI and AWS Bedrock run in parallel
uvicorn api.main:app --reload     # UI at http://localhost:8000, OpenAPI at /docs
```

CLI flags: `--provider openai` (run only one provider), `--email` (also send, if SMTP is configured), `--keep-history`.

**Reports dashboard:** open `outputs/dashboard.html` (straight from disk, or at http://localhost:8000/dashboard).
It shows one card per week with both providers' results and whether their verdicts agree. Clicking a card opens that report's own page (`outputs/runs/<id>/view.html`) with four tabs, each showing OpenAI and Bedrock **side by side**: Email, Investigation (aligned per anomaly group: searches, documents found, critic verdicts, charts), Trace, and Comparison (verdict per anomaly, attempts, LLM calls, latency, tokens, guardrail).
**▶ Run a week** in the menu bar starts a report with live progress for both providers; **⚙ Settings** shows both provider configurations (read-only) with a *Test connection* button for each.
Each week keeps only its latest report: re-running a week replaces the old one (`--keep-history`, or `keep_history: true` on `POST /runs`, keeps it). If one provider fails (e.g. Bedrock throttling), the other's report is kept and the report is marked *partial*. The pages rebuild after every report; by hand: `python -m delivery.dashboard`.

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

## Two providers side by side: OpenAI and AWS Bedrock

The agent is provider-agnostic. The graph, prompts, detector and code guards are identical; `providers.py` decides which vendor runs the models, and every report runs all configured providers in parallel (two threads, one LangGraph run each, provider passed in `config["configurable"]`).

| | OpenAI (default) | AWS Bedrock |
|---|---|---|
| Chat model | `gpt-5.4-mini` | any Bedrock chat model, set by `BEDROCK_CHAT_MODEL_ID` (e.g. an EU Claude inference profile) |
| Embeddings | `text-embedding-3-large`, 3072-d | Amazon Titan Text Embeddings V2, 1024-d |
| Qdrant collection | `saas_knowledge_base` | `saas_knowledge_base_bedrock` |
| Extra check | none | **Bedrock Guardrail contextual grounding check** on every finding |
| Auth | `OPENAI_API_KEY` | standard AWS credential chain (SSO / profile), no keys in `.env` |

Each provider has its own collection because vectors from different embedding models can't be compared. `python -m rag.indexer` indexes every configured provider.

Every LLM call records its latency and token usage in `trace.json`, which feeds the Comparison tab.

**Bedrock Guardrail.** After the report is written, `agent/guardrail.py` sends each finding to `ApplyGuardrail` with its anomaly data and supporting documents as the grounding source. Bedrock returns a GROUNDING score (is the text supported?) and a RELEVANCE score (does it answer "what moved and why?"). By default a failed check is flagged in the email and dashboard; with `BEDROCK_GUARDRAIL_ENFORCE=true` a failed confirmed finding is downgraded to "cause unconfirmed". This is a managed, model-independent second opinion next to the code guards.

**AWS setup**

1. Pick a region (`eu-central-1`). In the Bedrock console, open *Model access* and enable your chat model and *Titan Text Embeddings V2*.
2. Create an IAM user or SSO role with `infra/iam-policy.json`, then `aws configure sso` (or `aws configure --profile ravenstack`).
3. In `.env`: `AWS_PROFILE`, `AWS_REGION`, `BEDROCK_CHAT_MODEL_ID` (see `.env.example`).
4. `python -m infra.bedrock_setup guardrail` creates the guardrail and prints `BEDROCK_GUARDRAIL_ID` / `_VERSION` for `.env`.
5. `python -m infra.bedrock_setup check` (identity, embeddings, chat, guardrail), then `python -m rag.indexer --provider bedrock`.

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
providers.py          provider registry: chat model, embeddings, collection per provider; active-provider setting
rag/indexer.py        whole-doc embeddings, frontmatter -> payload, one collection per provider,
                      stable uuid5(slug) ids, sha256 change detection (tracked per provider)
rag/retriever.py      metadata filter FIRST (business_event: date within ±14 days;
                      seasonal_pattern: matching quarter), then similarity
agent/graph.py        LangGraph: load_data → detect_anomalies → [build_hypothesis → retrieve_context
                      → self_critique ↺ (max 2 retries)] → generate_chart → … → synthesize_report → send_email
agent/nodes.py        node implementations + anti-bluff guards enforced in code
agent/charts.py       matplotlib tools; the LLM picks chart + params via tool call
agent/guardrail.py    Bedrock Guardrail contextual grounding check on each finding (Bedrock runs)
delivery/email.py     Jinja template → email.html (inline images) + report.eml
api/main.py           FastAPI: /documents, /runs (BackgroundTasks), /runs/{id}, /runs/{id}/report,
                      /settings (read-only provider config), /providers/{p}/health
infra/                Bedrock setup script (guardrail + checks) and least-privilege IAM policy
```

Anti-bluffing is enforced in code, not only in prompts:
- If the critique says `sufficient` but cites no retrieved doc, it is downgraded to insufficient.
- Report citations are filtered to docs the critic accepted.
- An unconfirmed finding's "why" is forced to start with the unconfirmed label, and its citations are emptied.

## Tracing

- **LangSmith:** set `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY` in `.env` to see each run, every node and LLM call, and the retry loop.
- **Local:** without a key, each run still writes `outputs/runs/<id>/trace.json`, and `GET /runs/{id}` shows the live node, anomaly and attempt number.
