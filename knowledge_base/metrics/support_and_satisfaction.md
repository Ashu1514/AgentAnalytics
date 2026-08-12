---
doc_type: metric_glossary
title: Support Activity and Satisfaction
related_fields: [satisfaction_score, escalation_flag, resolution_time_hours]
---

## Overview

The `support_tickets` table carries three fields commonly used together as churn-risk indicators: `satisfaction_score` (a post-resolution rating, typically CSAT-style), `escalation_flag` (whether a ticket required escalation beyond first-line support), and `resolution_time_hours` (time to close). Individually each is a weak signal; used together on the same account, they form one of the more reliable early-warning combinations available for anomaly and churn-risk analysis.

## The three signals, individually

**Ticket volume.** A rising count of tickets for a given account over a short window often reflects growing friction with the product, and can be a precursor to contraction or churn. But volume alone is ambiguous — it can equally reflect healthy, deepening adoption (more usage surfaces more questions). Volume should be read alongside the other two signals, not treated as a standalone red flag.

**Escalation rate.** The share of an account's tickets that required escalation is a stronger and more specific signal than raw volume: escalation implies first-line support could not resolve the issue, which is a more direct indicator of a serious or unresolved problem. Accounts with an elevated escalation rate relative to their own history, or relative to their tier's typical rate, should be treated as meaningfully higher churn risk.

**Satisfaction score.** Low `satisfaction_score` values, especially when clustered across multiple tickets on the same account rather than isolated to one bad interaction, are one of the more direct leading indicators available — they reflect the customer's own stated assessment rather than an inferred proxy. A single low score on an otherwise-normal account is much less concerning than a sustained downward trend.

**Resolution time.** Long `resolution_time_hours` compounds the other two signals: slow resolution tends to depress satisfaction scores on that same ticket, and it increases the odds that a related follow-up ticket gets escalated. An account with a pattern of slow resolutions over time carries elevated churn probability even if any single ticket looks unremarkable.

## Reading the signals together

None of these three fields is individually deterministic for churn. The useful pattern for anomaly review is to check whether an account (or a cohort of accounts) shows multiple elevated signals *simultaneously* — e.g., rising ticket volume **and** an above-normal escalation share **and** below-average satisfaction. That combination should be treated as materially elevated churn risk and is worth surfacing even before a `churn_flag` appears, since it's a leading rather than lagging indicator.

Conversely, a single elevated metric in isolation — one long-resolution ticket, one low score, one escalated ticket — is ordinary noise in any active support queue and shouldn't be treated as an anomaly on its own.

## What this doesn't cover

This document is about interpreting the three fields above. It does not cover `is_beta_feature` from `feature_usage` — that field has been checked and confirmed to be noise, not a meaningful signal, and should not be treated as related to support or satisfaction patterns despite superficially sounding feature-related.

## Related docs

- [[churn_and_reasons]] for how support-driven churn is coded via `reason_code = support`
