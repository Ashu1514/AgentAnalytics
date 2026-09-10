"""Knowledge-base indexer: whole-document embeddings into Qdrant.

Each markdown file is one coherent idea (~500-900 tokens), so it is embedded
whole, no chunking. Frontmatter becomes filterable payload metadata.

Change detection: sha256 per file (stored in SaaSAnalytics.db). Only changed
files are re-embedded. Point id = uuid5(file slug), so re-indexing a file
*replaces* its point instead of adding a duplicate.

Run:  python -m rag.indexer            (incremental)
      python -m rag.indexer --force    (re-embed everything)
"""
import datetime as dt
import hashlib
import sys
import uuid
from pathlib import Path

import frontmatter
from langchain_core.documents import Document
from langchain_openai import OpenAIEmbeddings
from langchain_qdrant import QdrantVectorStore
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PayloadSchemaType, VectorParams

from config import COLLECTION, EMBEDDING_MODEL, KNOWLEDGE_BASE, QDRANT_URL
from database.ragMetadata import deleteHash, getAllFileFromFolder, getHash, saveHash

VALID_DOC_TYPES = {"metric_glossary", "seasonal_pattern", "business_event"}
EMBED_DIM = 3072  # text-embedding-3-large
_NS = uuid.UUID("6f1c1d2e-8a7b-4c1e-9a34-5b2d0c7e9f10")

_client = None
_store = None


def client() -> QdrantClient:
    global _client
    if _client is None:
        _client = QdrantClient(url=QDRANT_URL)
    return _client


def ensure_collection() -> bool:
    """Create the collection if missing. Returns True if it had to be created."""
    c = client()
    if c.collection_exists(COLLECTION):
        return False
    c.create_collection(COLLECTION, vectors_config=VectorParams(size=EMBED_DIM, distance=Distance.COSINE))
    for field, schema in [("metadata.doc_type", PayloadSchemaType.KEYWORD),
                          ("metadata.season", PayloadSchemaType.KEYWORD),
                          ("metadata.date_ts", PayloadSchemaType.INTEGER)]:
        c.create_payload_index(COLLECTION, field_name=field, field_schema=schema)
    return True


def store() -> QdrantVectorStore:
    global _store
    if _store is None:
        ensure_collection()
        _store = QdrantVectorStore(client=client(), collection_name=COLLECTION,
                                   embedding=OpenAIEmbeddings(model=EMBEDDING_MODEL))
    return _store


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


def upsert_document(doc: Document) -> None:
    store().add_documents([doc], ids=[point_id(doc.metadata["slug"])])


def delete_document(slug: str) -> None:
    client().delete(COLLECTION, points_selector=[point_id(slug)])


def kb_files() -> list[Path]:
    return sorted(p for p in KNOWLEDGE_BASE.rglob("*.md") if p.name.lower() != "readme.md")


def sync(force: bool = False) -> dict:
    """Incremental sync of knowledge_base/ -> Qdrant."""
    created = ensure_collection()
    force = force or created  # collection was wiped -> stored hashes are lies
    changed, skipped = [], 0
    for path in kb_files():
        text = path.read_text(encoding="utf-8")
        h = hashlib.sha256(text.encode()).hexdigest()
        if not force and getHash(filePath=path) == h:
            skipped += 1
            continue
        doc = parse_markdown(text, slug_for(path))
        upsert_document(doc)
        saveHash(filePath=path, hash=h)
        changed.append(doc.metadata["slug"])

    current = {str(p) for p in kb_files()}
    removed = []
    for fp in getAllFileFromFolder(folderPath=KNOWLEDGE_BASE.resolve()):
        if fp not in current:
            slug = Path(fp).resolve().relative_to(KNOWLEDGE_BASE.resolve()).with_suffix("").as_posix()
            delete_document(slug)
            deleteHash(filePath=fp)
            removed.append(slug)
    # Clean up points written by the old rag/chunking.py (random ids, no slug).
    from qdrant_client.models import Filter, IsEmptyCondition, PayloadField
    client().delete(COLLECTION, points_selector=Filter(must=[IsEmptyCondition(is_empty=PayloadField(key="metadata.slug"))]))
    return {"indexed": changed, "unchanged": skipped, "removed": removed}


def list_documents() -> list[dict]:
    points, _ = client().scroll(COLLECTION, limit=500, with_payload=True, with_vectors=False)
    return sorted((p.payload["metadata"] for p in points), key=lambda m: m.get("slug", ""))


if __name__ == "__main__":
    print(sync(force="--force" in sys.argv))
