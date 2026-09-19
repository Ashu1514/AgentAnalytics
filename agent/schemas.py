"""Structured-output contracts for every LLM node. Structured output is what
lets the graph make *deterministic* routing decisions from LLM judgments."""
from typing import Literal

from pydantic import BaseModel, Field

DocType = Literal["business_event", "seasonal_pattern", "metric_glossary"]


class Hypothesis(BaseModel):
    rationale: str = Field(description="1-3 sentences: what might cause this anomaly and what evidence would confirm it")
    query: str = Field(description="Search query for the knowledge base, phrased like the documents would describe the cause")
    doc_types: list[DocType] = Field(description="Which document types to search. business_event = dated incidents near this week; seasonal_pattern = recurring calendar effects; metric_glossary = definitions/mechanics")


class RetrievalCritique(BaseModel):
    """The spec's critique schema, plus `supporting_doc_slugs` so citations in
    the final report are grounded in what the critic actually accepted."""
    sufficient: bool = Field(description="True ONLY if a retrieved document identifies a specific cause that matches this anomaly's timing, metric and direction")
    confidence: int = Field(ge=1, le=5, description="1 = no real support, 5 = document states this exact cause for this exact week")
    reasoning: str = Field(description="Why the context does or does not explain the anomaly. Name the decisive document or the missing piece.")
    refined_query: str | None = Field(description="If insufficient: a different query to try next (not a paraphrase of a previous one). Null if sufficient.")
    supporting_doc_slugs: list[str] = Field(description="Slugs of retrieved documents that genuinely support the explanation (subset of the retrieved slugs). Empty if none.")


class AnomalyFinding(BaseModel):
    group_id: str
    headline: str = Field(description="One line, plain English, includes the number and direction, e.g. 'Support tickets up 3.9x vs 6-month average'")
    what_moved: str = Field(description="2-3 sentences of data facts only: the value, the baselines, which segments drove it")
    why: str = Field(description="2-4 sentences explaining the cause, ONLY from the cited documents. If status is unconfirmed, say the cause is not confirmed and what should be checked manually.")
    recommended_action: str = Field(description="One concrete next step for leadership or an owner team")
    citations: list[str] = Field(description="Document slugs used in `why`. Must come from that anomaly's supporting_doc_slugs. Empty when unconfirmed.")


class SummarySegment(BaseModel):
    text: str = Field(description="A phrase or clause of the summary. Segments are concatenated in order, so include spacing/punctuation.")
    tone: Literal["positive", "negative", "neutral"] = Field(
        description="Business impact of THIS fact: positive = good for the business (e.g. incident resolved, more paid signups), "
                    "negative = bad (e.g. ticket spike, downgrades, low-quality leads), neutral = connective text or context. "
                    "Judge impact, not direction: 'tickets up' is negative.")


class Report(BaseModel):
    summary_segments: list[SummarySegment] = Field(
        description="3-5 sentence leadership summary of the week, split into segments. Only short key facts "
                    "(a few words each) get positive/negative tone; everything else is neutral.")
    findings: list[AnomalyFinding]
