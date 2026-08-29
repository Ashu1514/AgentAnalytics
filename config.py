"""Central configuration. Everything reads paths/env from here so scripts work
regardless of the current working directory."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")

# --- data ---
RAVENSTACK_DB = ROOT / "RavenStack.db"          # raw Kaggle tables + work_* + rollups
RAG_META_DB = ROOT / "SaaSAnalytics.db"         # file-hash bookkeeping for the indexer
KNOWLEDGE_BASE = ROOT / "knowledge_base"
OUTPUT_DIR = ROOT / "outputs"                    # run reports, charts, run state
OUTPUT_DIR.mkdir(exist_ok=True)

# --- vector store ---
QDRANT_URL = os.getenv("QDRANT_CLIENT", "http://localhost:6333")
COLLECTION = os.getenv("BUSINESS_DOCS_COLLECTION", "saas_knowledge_base")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "text-embedding-3-large")

# --- LLM ---
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-5.4-mini")

# --- agent ---
MAX_RETRIES = 2            # self-critique retries per anomaly (so up to 3 attempts)
MAX_ANOMALIES = 5          # cap investigated anomalies per run (cost control)
EVENT_WINDOW_DAYS = 14     # business_event docs must be within +/- this of the anomaly week

# --- email (SMTP). If SMTP_HOST is unset, the email is written to disk only (dry run). ---
SMTP_HOST = os.getenv("SMTP_HOST")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD")
EMAIL_FROM = os.getenv("EMAIL_FROM", SMTP_USER or "anomaly-agent@ravenstack.local")
EMAIL_TO = [e.strip() for e in os.getenv("EMAIL_TO", "").split(",") if e.strip()]
