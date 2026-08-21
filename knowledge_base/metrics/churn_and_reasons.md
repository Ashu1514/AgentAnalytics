---
doc_type: metric_glossary
title: Churn and Reason Codes
related_fields: [churn_flag, reason_code]
---

## Overview

Churn is the loss of a paying account, flagged by `churn_flag = true` on the `subscriptions` table and detailed further via `churn_events.reason_code`. This document covers how to read the reason codes and how to reason about churn *rates*, since a raw churn count is rarely meaningful without a rate and a benchmark to compare it to.

## The six reason codes

- **pricing** — the account left over cost, or a perceived mismatch between price and value. Often correlates with downgrade attempts or support tickets about billing prior to churn.
- **support** — a poor support experience (slow response, unresolved issues, repeated escalations) drove the departure. Cross-reference with `support_tickets` for the account before churn.
- **budget** — an internal budget cut or reprioritization at the customer ended the subscription, independent of product satisfaction. This is a demand-side reason, not a product-quality signal.
- **features** — the product lacked functionality the account needed. Distinct from `support`: the product may have worked as designed and support may have been fine, but capability was insufficient.
- **competitor** — the account switched to a competing product. The strongest signal of competitive pressure among the six codes.
- **unknown** — no clear reason was captured at cancellation. Treat any spike concentrated in `unknown` with caution — it usually reflects a gap in exit-survey or CS-notes capture rather than a real shift in churn cause, and shouldn't be root-caused as if it were a specific reason.

## Gross MRR churn rate

Gross MRR churn rate measures revenue lost to contraction and full cancellation over a period, deliberately ignoring any offsetting expansion or reactivation revenue. It answers "how much revenue did we lose," full stop, independent of how much we gained back elsewhere.

**Formula:** (churned MRR + contracted MRR) ÷ starting MRR

**Worked example:** if RavenStack starts a month at $100,000 MRR and loses $6,000 to full cancellations plus $2,000 to downgrades/seat reductions, gross MRR churn rate is ($6,000 + $2,000) ÷ $100,000 = 8%.

By construction, gross MRR churn rate can never be negative, and it will always be greater than or equal to net MRR churn rate, since net churn nets out expansion and reactivation while gross churn does not. If you see gross churn reported as lower than net churn for the same period, that's a calculation error, not a real result.

## Benchmarks (context only)

| Company stage | Typical monthly gross MRR churn |
|---|---|
| Early-stage (under ~$10K MRR) | 8–9% |
| Established (over ~$10K MRR) | 4–5% |

These are general industry reference points for sanity-checking whether a given week or month's churn looks unusually high, not RavenStack-specific targets — use them as a rough sense of scale, not a pass/fail bar.

## Negative churn

Negative churn is the state where expansion and reactivation MRR from the existing customer base exceeds MRR lost to churn and contraction in the same period — meaning revenue from the existing base grows even before counting any new business. It's a strong signal of product-market fit and durable unit economics, and is generally treated as an aspirational benchmark rather than a default expectation; industry research suggests it's achieved by a minority of companies even at meaningful scale. If a period shows negative net churn, that's noteworthy and worth highlighting rather than something to expect every period.

## Related docs

- [[mrr_and_revenue]] for how churn fits into the broader MRR movement taxonomy
- [[plan_tier_and_seats]] for how seat-level contraction distinguishes from full churn
- [[support_and_satisfaction]] for signals that often precede `support`-coded churn
