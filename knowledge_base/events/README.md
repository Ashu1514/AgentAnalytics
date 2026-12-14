# knowledge_base/events/

## Purpose

This directory holds temporal context for the RavenStack anomaly-detection agent: documents that explain *when* and *why* a metric might move, as opposed to `knowledge_base/metrics/`, which explains *what a field or metric means* in the abstract. When the agent is explaining a weekly anomaly, `metrics/` docs supply the definitions and mechanics, and `events/` docs supply candidate real-world causes tied to specific dates or times of year.

There are two distinct doc types in this directory, and they should not be conflated.

## Doc type: `seasonal_pattern`

A recurring, well-known business pattern tied to a time of year — not a specific one-off date. Seasonal patterns describe rhythms that plausibly recur every year (year-end budget cycles, summer slowdowns, back-to-school ramps) and are grounded in general industry behavior rather than a single incident.

Two rules govern how these docs should be written:

1. **State whether RavenStack's own data confirms the pattern.** A seasonal pattern doc should never silently assume that a well-known industry rhythm also shows up in RavenStack's historical data. If the pattern has been checked against RavenStack data and confirmed, say so. If it's been checked and *not* confirmed, say so explicitly and just as prominently — don't let a doc imply a statistical finding that hasn't actually been verified. If it hasn't been checked at all, say that too.
2. **Keep it general, not dated.** A seasonal pattern doc describes a recurring window (a quarter, a month, "the week before a major holiday"), never a specific year's date range. If you find yourself writing a specific `YYYY-MM-DD`, that content belongs in a `business_event` doc instead, possibly cross-referenced from the seasonal doc.

## Doc type: `business_event`

A specific, one-off dated incident: an outage, a pricing-page change, a marketing campaign, a data migration, a major customer's public incident, etc. Each file documents something that happened on (or during) a known date or date range and may plausibly explain an anomaly observed in that specific week.

The `business_event` files here are the ground truth for evaluation. Each one matches an incident injected by `pipeline/inject.py` (or, for `2024-12-23_year_end_plan_review.md`, a natural spike in the data), so a run can be checked against a known cause. One injected incident, the 2024-12-09 Enterprise → Pro downgrades, deliberately has **no** document: it tests that the agent reports "cause unconfirmed" instead of borrowing a nearby event.

Do not create speculative `business_event` files. A dated event that never happened poisons the knowledge base with false grounding: the agent would "explain" anomalies with invented incidents. Add one only when it matches an actual planned or injected event.

## Frontmatter schema

```yaml
---
doc_type: seasonal_pattern | business_event
title: <short title>
related_fields: [<field names>]
date: <only for business_event, ISO date, e.g. 2026-03-14>
season: <only for seasonal_pattern, e.g. "Q4" or "December">
---
```

`date` and `season` are mutually exclusive — a file should carry exactly one of the two, matching its `doc_type`. Never include both, and never include neither.

## File naming convention

| doc_type | Path pattern | Example |
|---|---|---|
| `seasonal_pattern` | `events/<slug>.md` | `events/q4_budget_review_season.md` |
| `business_event` | `events/<YYYY-MM-DD>_<slug>.md` | `events/2026-03-14_checkout_outage.md` |

The date prefix on `business_event` filenames is intentional beyond just matching the frontmatter `date` field: it keeps dated events sortable chronologically in a plain directory listing, which matters once this directory holds many of them alongside a much smaller, static set of seasonal patterns.

## Authoring checklist

Before adding a new file to this directory:

- [ ] Confirm the correct `doc_type` — a one-off incident is never `seasonal_pattern`, and a recurring calendar rhythm is never `business_event`.
- [ ] Confirm the filename matches the naming convention for that doc type.
- [ ] Confirm frontmatter has exactly one of `date` / `season`, matching `doc_type`.
- [ ] For `seasonal_pattern` docs, state explicitly whether the pattern has been checked against RavenStack's actual data, and what was found.
- [ ] For `business_event` docs, only add them once the specific date is finalized — never speculatively.
