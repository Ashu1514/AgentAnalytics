"""Knowledge-base indexer: whole-document embeddings into Qdrant.

Each markdown file is one coherent idea (~500-900 tokens), so it is embedded
whole, no chunking. Frontmatter becomes filterable payload metadata.

Change detection: sha256 per file (stored in SaaSAnalytics.db). Only changed
files are re-embedded. Point id = uuid5(file slug), so re-indexing a file
*replaces* its point instead of adding a duplicate.

Each provider (OpenAI, AWS Bedrock) has its own collection, because vectors
from different embedding models can't be compared. sync() indexes every
configured provider; hashes are tracked per provider.

Run:  python -m rag.indexer                       (incremental, all configured providers)
      python -m rag.indexer --force               (re-embed everything)
      python -m rag.indexer --provider bedrock    (one provider only)
"""
import datetime as dt
import hashlib
import json
import sys
import uuid
from pathlib import Path

import frontmatter
from langchain_core.documents import Document
from langchain_qdrant import QdrantVectorStore
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PayloadSchemaType, VectorParams

from config import KNOWLEDGE_BASE, QDRANT_URL
from database.ragMetadata import deleteHash, getAllFileFromFolder, getHash, saveHash
from providers import configured_providers, embeddings, profile

VALID_DOC_TYPES = {"metric_glossary", "seasonal_pattern", "business_event"}
_NS = uuid.UUID("6f1c1d2e-8a7b-4c1e-9a34-5b2d0c7e9f10")

_client = None
_stores: dict[str, QdrantVectorStore] = {}


def client() -> QdrantClient:
    global _client
    if _client is None:
        _client = QdrantClient(url=QDRANT_URL)
    return _client


def _hash_key(path, provider: str) -> str:
    # OpenAI keeps the original key (plain path) so existing hashes stay valid.
    return str(path) if provider == "openai" else f"{provider}::{path}"


def ensure_collection(provider: str) -> bool:
    """Create the provider's collection if missing. Returns True if it had to be created."""
    c = client()
    p = profile(provider)
    if c.collection_exists(p.collection):
        return False
    c.create_collection(p.collection, vectors_config=VectorParams(size=p.embed_dim, distance=Distance.COSINE))
    for field, schema in [("metadata.doc_type", PayloadSchemaType.KEYWORD),
                          ("metadata.season", PayloadSchemaType.KEYWORD),
                          ("metadata.date_ts", PayloadSchemaType.INTEGER)]:
        c.create_payload_index(p.collection, field_name=field, field_schema=schema)
    return True


def store(provider: str) -> QdrantVectorStore:
    if provider not in _stores:
        ensure_collection(provider)
        _stores[provider] = QdrantVectorStore(client=client(), collection_name=profile(provider).collection,
                                              embedding=embeddings(provider))
    return _stores[provider]


def slug_for(path: Path) -> str:
    return path.resolve().relative_to(KNOWLEDGE_BASE.resolve()).with_suffix("").as_posix()


def point_id(slug: str) -> str:
    return str(uuid.uuid5(_NS, slug))


def parse_markdown(text: str, slug: str) -> Document:
    """Parse + validate frontmatter. Raises ValueError on schema violations."""
    post = frontmatter.loads(text)
    md = dict(post.metadata)
    doc_type = md.get("doc_type")
    if doc_type not in VALID_DOC_TYPES:
        raise ValueError(f"{slug}: doc_type must be one of {sorted(VALID_DOC_TYPES)}, got {doc_type!r}")
    if not md.get("title"):
        raise ValueError(f"{slug}: missing title")
    if doc_type == "business_event":
        if "date" not in md or "season" in md:
            raise ValueError(f"{slug}: business_event needs `date` and no `season`")
        d = md["date"]
        d = d if isinstance(d, dt.date) else dt.date.fromisoformat(str(d))
        md["date"] = d.isoformat()                        # JSON-safe
        md["date_ts"] = int(dt.datetime(d.year, d.month, d.day).timestamp())  # for range filters
    elif doc_type == "seasonal_pattern":
        if "season" not in md or "date" in md:
            raise ValueError(f"{slug}: seasonal_pattern needs `season` and no `date`")
        md["season"] = str(md["season"])
    md["related_fields"] = list(md.get("related_fields") or [])
    md["slug"] = slug
    md["fileHash"] = hashlib.sha256(text.encode()).hexdigest()
    return Document(page_content=post.content, metadata=md)


def upsert_document(doc: Document, providers: list[str] | None = None, path: Path | None = None) -> list[str]:
    """Embed + upsert into each provider's collection (default: all configured)."""
    done = []
    for p in providers or configured_providers():
        store(p).add_documents([doc], ids=[point_id(doc.metadata["slug"])])
        if path is not None:
            saveHash(filePath=_hash_key(path, p), hash=doc.metadata["fileHash"])
        done.append(p)
    return done


def delete_document(slug: str, provider: str) -> None:
    client().delete(profile(provider).collection, points_selector=[point_id(slug)])


def kb_files() -> list[Path]:
    return sorted(p for p in KNOWLEDGE_BASE.rglob("*.md") if p.name.lower() != "readme.md")


def sync(force: bool = False, providers: list[str] | None = None) -> dict:
    """Incremental sync of knowledge_base/ -> Qdrant, per provider."""
    return {p: _sync_one(p, force) for p in (providers or configured_providers())}


def _sync_one(provider: str, force: bool) -> dict:
    created = ensure_collection(provider)
    force = force or created  # collection was wiped -> stored hashes are lies
    changed, skipped = [], 0
    for path in kb_files():
        text = path.read_text(encoding="utf-8")
        h = hashlib.sha256(text.encode()).hexdigest()
        if not force and getHash(filePath=_hash_key(path, provider)) == h:
            skipped += 1
            continue
        doc = parse_markdown(text, slug_for(path))
        upsert_document(doc, [provider], path)
        changed.append(doc.metadata["slug"])

    current = {_hash_key(p, provider) for p in kb_files()}
    prefix = _hash_key(KNOWLEDGE_BASE.resolve(), provider)
    removed = []
    for key in getAllFileFromFolder(folderPath=prefix):
        if key not in current:
            fp = key.split("::", 1)[-1]
            slug = Path(fp).resolve().relative_to(KNOWLEDGE_BASE.resolve()).with_suffix("").as_posix()
            delete_document(slug, provider)
            deleteHash(filePath=key)
            removed.append(slug)
    # Clean up points written by the old rag/chunking.py (random ids, no slug).
    from qdrant_client.models import Filter, IsEmptyCondition, PayloadField
    client().delete(profile(provider).collection,
                    points_selector=Filter(must=[IsEmptyCondition(is_empty=PayloadField(key="metadata.slug"))]))
    return {"indexed": changed, "unchanged": skipped, "removed": removed}


def list_documents(provider: str = "openai") -> list[dict]:
    ensure_collection(provider)
    points, _ = client().scroll(profile(provider).collection, limit=500, with_payload=True, with_vectors=False)
    return sorted((p.payload["metadata"] for p in points), key=lambda m: m.get("slug", ""))


if __name__ == "__main__":
    only = sys.argv[sys.argv.index("--provider") + 1] if "--provider" in sys.argv else None
    print(json.dumps(sync(force="--force" in sys.argv, providers=[only] if only else None), indent=2))
