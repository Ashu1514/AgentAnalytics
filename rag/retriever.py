"""Metadata-filtered retrieval.

Similarity alone is the wrong ranking for dated events: an outage doc from 8
months ago can be semantically closer to "support tickets spiked" than
anything else. So each doc_type is queried with its own hard filter FIRST,
then ranked by similarity inside that filtered set:

  business_event    date within +/- EVENT_WINDOW_DAYS of the anomaly week
  seasonal_pattern  season matches the anomaly week's quarter (or month name)
  metric_glossary   no filter (evergreen definitions)
"""
import datetime as dt

from qdrant_client.models import FieldCondition, Filter, MatchAny, MatchValue, Range

from config import EVENT_WINDOW_DAYS
from rag.indexer import store

PER_TYPE_K = {"business_event": 3, "seasonal_pattern": 2, "metric_glossary": 3}


def _filter_for(doc_type: str, week_start: str) -> Filter:
    must = [FieldCondition(key="metadata.doc_type", match=MatchValue(value=doc_type))]
    ws = dt.date.fromisoformat(week_start)
    if doc_type == "business_event":
        lo = dt.datetime.combine(ws - dt.timedelta(days=EVENT_WINDOW_DAYS), dt.time())
        hi = dt.datetime.combine(ws + dt.timedelta(days=6 + EVENT_WINDOW_DAYS), dt.time())
        must.append(FieldCondition(key="metadata.date_ts",
                                   range=Range(gte=int(lo.timestamp()), lte=int(hi.timestamp()))))
    elif doc_type == "seasonal_pattern":
        quarter = f"Q{(ws.month - 1) // 3 + 1}"
        must.append(FieldCondition(key="metadata.season",
                                   match=MatchAny(any=[quarter, ws.strftime("%B")])))
    return Filter(must=must)


def retrieve(query: str, week_start: str, doc_types: list[str] | None = None,
             provider: str = "openai") -> list[dict]:
    """Search the provider's own collection (its embeddings must match the query's)."""
    doc_types = doc_types or list(PER_TYPE_K)
    results = []
    for doc_type in doc_types:
        hits = store(provider).similarity_search_with_score(
            query, k=PER_TYPE_K.get(doc_type, 3), filter=_filter_for(doc_type, week_start))
        for doc, score in hits:
            m = doc.metadata
            results.append({
                "slug": m["slug"], "title": m["title"], "doc_type": m["doc_type"],
                "date": m.get("date"), "season": m.get("season"),
                "score": round(float(score), 4), "content": doc.page_content,
            })
    return results
