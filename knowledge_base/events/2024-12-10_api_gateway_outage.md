---
doc_type: business_event
title: API Gateway Outage (Dec 10-11, 2024)
related_fields: [support_tickets, priority, escalation_flag, satisfaction_score, resolution_time_hours, error_count]
date: 2024-12-10
synthetic_injection: B
---

## What happened

On Tuesday 2024-12-10 at about 09:40 UTC, a configuration change to RavenStack's API gateway caused intermittent 5xx errors and timeouts for a large share of feature requests. The change was rolled back after the first wave of reports, but a connection-pool exhaustion problem it had triggered kept errors elevated through Wednesday 2024-12-11. Full recovery was declared on 2024-12-11 at about 22:00 UTC. Total degraded window: roughly 36 hours.

The outage affected paid accounts across all tiers. It was not a data-loss incident.

## Observed impact

- **Feature errors:** `error_count` per usage event jumped sharply on 2024-12-10 and 2024-12-11. Users retried failing actions, so raw feature usage *event* counts also went up during the window. That rise reflects retries, not real engagement growth.
- **Support load:** about 70 additional tickets in two days, mostly `urgent` or `high` priority. Nearly all of them were escalated to engineering (`escalation_flag = 1`), since first-line support could not resolve gateway errors.
- **Resolution and satisfaction:** outage tickets stayed open for 30 to 72 hours, until the fix rolled out. Post-resolution satisfaction scores on these tickets were 1 or 2 out of 5.

## How to interpret related anomalies

For the week of 2024-12-09, spikes in support ticket volume, escalation rate, feature error rate and feature usage events, and a drop in average satisfaction, all share this one root cause. They should be reported as one incident, not as independent problems. Ticket volume and error rates were back to normal by the week of 2024-12-16.

This incident does **not** explain plan-tier changes, downgrades or MRR movement in the same week. Engineering's post-mortem found no outage-related cancellations or downgrade requests in support tickets.

## Status

Post-mortem completed 2024-12-13. Action items: staged gateway config rollouts, a connection-pool alert threshold, and an incident status page.
