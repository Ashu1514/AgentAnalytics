"""Model providers: the only place that knows which vendor runs the models.

The graph, prompts, guards and detector are provider-agnostic. A run picks a
provider ("openai" or "bedrock") and every node asks this module for its chat
model, embeddings and vector collection.

Why two Qdrant collections: embeddings from different models live in different
vector spaces (and here even different sizes, 3072 vs 1024). A query embedded
by one model can't be compared with vectors from another, so each provider
gets its own collection, indexed from the same markdown files.

Every report runs all configured providers in parallel (agent/run.py) so they
can be compared side by side. The settings page only displays this config.
"""
import os
from dataclasses import asdict, dataclass

import config  # noqa: F401  (loads .env before the getenv calls below)

PROVIDERS = ("openai", "bedrock")
AWS_REGION = os.getenv("AWS_REGION", "eu-central-1")


@dataclass(frozen=True)
class Profile:
    name: str
    label: str
    chat_model: str
    embedding_model: str
    embed_dim: int
    collection: str
    region: str | None = None


def profile(provider: str) -> Profile:
    if provider == "openai":
        return Profile(
            name="openai", label="OpenAI",
            chat_model=os.getenv("OPENAI_MODEL", "gpt-5.4-mini"),
            embedding_model=os.getenv("EMBEDDING_MODEL", "text-embedding-3-large"), embed_dim=3072,
            collection=os.getenv("BUSINESS_DOCS_COLLECTION", "saas_knowledge_base"))
    if provider == "bedrock":
        return Profile(
            name="bedrock", label="AWS Bedrock",
            chat_model=os.getenv("BEDROCK_CHAT_MODEL_ID", ""),
            embedding_model=os.getenv("BEDROCK_EMBEDDING_MODEL_ID", "amazon.titan-embed-text-v2:0"),
            embed_dim=int(os.getenv("BEDROCK_EMBED_DIM", "1024")),
            collection=os.getenv("BEDROCK_DOCS_COLLECTION", "saas_knowledge_base_bedrock"),
            region=AWS_REGION)
    raise ValueError(f"unknown provider {provider!r}, expected one of {PROVIDERS}")


def configured(provider: str) -> tuple[bool, str]:
    """Cheap, offline check: are the settings this provider needs present?"""
    if provider == "openai":
        ok = bool(os.getenv("OPENAI_API_KEY"))
        return ok, "" if ok else "OPENAI_API_KEY not set"
    if provider == "bedrock":
        if not os.getenv("BEDROCK_CHAT_MODEL_ID"):
            return False, "BEDROCK_CHAT_MODEL_ID not set"
        return True, ""
    return False, "unknown provider"


def configured_providers() -> list[str]:
    return [p for p in PROVIDERS if configured(p)[0]]


def describe(provider: str) -> dict:
    ok, why = configured(provider)
    d = asdict(profile(provider))
    d.update(configured=ok, problem=why or None,
             guardrail=bool(guardrail_config()) if provider == "bedrock" else None)
    return d


# ---------------------------------------------------------------- factories
_chat_cache: dict[str, object] = {}
_emb_cache: dict[str, object] = {}


def _boto_config():
    from botocore.config import Config
    # Back off and retry short throttling bursts, but fail fast on a hard quota
    # (8 adaptive retries took ~5 minutes per call when the account quota was 0).
    attempts = int(os.getenv("BEDROCK_MAX_ATTEMPTS", "4"))
    return Config(retries={"max_attempts": attempts, "mode": "adaptive"}, read_timeout=120)


def chat_model(provider: str):
    if provider not in _chat_cache:
        p = profile(provider)
        ok, why = configured(provider)
        if not ok:
            raise RuntimeError(f"{provider} is not configured: {why}")
        if provider == "openai":
            from langchain_openai import ChatOpenAI
            _chat_cache[provider] = ChatOpenAI(model=p.chat_model)
        else:
            from langchain_aws import ChatBedrockConverse
            _chat_cache[provider] = ChatBedrockConverse(
                model_id=p.chat_model, region_name=p.region, temperature=0, max_tokens=4096,
                config=_boto_config())
    return _chat_cache[provider]


def embeddings(provider: str):
    if provider not in _emb_cache:
        p = profile(provider)
        if provider == "openai":
            from langchain_openai import OpenAIEmbeddings
            _emb_cache[provider] = OpenAIEmbeddings(model=p.embedding_model)
        else:
            from langchain_aws import BedrockEmbeddings
            _emb_cache[provider] = BedrockEmbeddings(
                model_id=p.embedding_model, region_name=p.region, config=_boto_config(),
                dimensions=p.embed_dim, normalize=True)
    return _emb_cache[provider]


def tool_choice_any(provider: str) -> str:
    """'Must call a tool' is spelled differently per API: OpenAI 'required', Bedrock Converse 'any'."""
    return "required" if provider == "openai" else "any"


# ---------------------------------------------------------------- guardrail
def guardrail_config() -> dict | None:
    gid = os.getenv("BEDROCK_GUARDRAIL_ID")
    if not gid:
        return None
    return {"id": gid, "version": os.getenv("BEDROCK_GUARDRAIL_VERSION", "DRAFT")}


def bedrock_runtime():
    import boto3
    return boto3.client("bedrock-runtime", region_name=AWS_REGION, config=_boto_config())


# ---------------------------------------------------------------- health
def health(provider: str) -> dict:
    """Live check: one tiny embedding + one tiny chat call. Costs a fraction of a cent."""
    import time
    out = {"provider": provider, "ok": False, "checks": []}
    ok, why = configured(provider)
    if not ok:
        out["checks"].append({"check": "config", "ok": False, "detail": why})
        return out
    for name, fn in [("embeddings", lambda: len(embeddings(provider).embed_query("health check"))),
                     ("chat", lambda: chat_model(provider).invoke("Reply with the single word OK.").content)]:
        t = time.perf_counter()
        try:
            detail = fn()
            out["checks"].append({"check": name, "ok": True, "ms": round((time.perf_counter() - t) * 1000),
                                  "detail": str(detail)[:60]})
        except Exception as e:
            out["checks"].append({"check": name, "ok": False, "detail": f"{type(e).__name__}: {e}"[:300]})
    if provider == "bedrock" and guardrail_config():
        g = guardrail_config()
        try:
            r = bedrock_runtime().apply_guardrail(
                guardrailIdentifier=g["id"], guardrailVersion=g["version"], source="OUTPUT",
                content=[{"text": {"text": "Support tickets rose.", "qualifiers": ["grounding_source"]}},
                         {"text": {"text": "Why did tickets rise?", "qualifiers": ["query"]}},
                         {"text": {"text": "Support tickets rose.", "qualifiers": ["guard_content"]}}])
            out["checks"].append({"check": "guardrail", "ok": True, "detail": r.get("action")})
        except Exception as e:
            out["checks"].append({"check": "guardrail", "ok": False, "detail": f"{type(e).__name__}: {e}"[:300]})
    out["ok"] = all(c["ok"] for c in out["checks"])
    return out
