---
doc_type: business_event
title: Year-End Plan Review and Self-Serve Plan Changes
related_fields: [downgrade_flag, upgrade_flag, plan_tier, seats, mrr_amount]
date: 2024-12-23
synthetic_context: Dummy business event written to explain the natural downgrade spike in the week of 2024-12-23. Not a real RavenStack incident.
---

## What happened

On Monday 2024-12-23 the Customer Success team launched its annual year-end plan review. Every account admin received an email with a "Your 2024 in RavenStack" usage report: active vs. licensed seats, the features their team used most, and a recommended plan for the coming year.

For this review only, the in-app billing page let admins change plan tier or seat count themselves until 2025-01-10, with no sales call and no mid-term change fee. Normally a plan change outside the renewal date needs a request to the account manager. The window was opened so that teams could right-size before January renewals and new-year budgets.

The review email went out on 2024-12-23. Plan changes recorded before that date are not part of this program.

## Observed impact

- **Downgrades rose sharply.** Subscription downgrades in the week of 2024-12-23 were about three times the six-month weekly average. They were spread across all three plan tiers rather than concentrated in one, which fits admins acting on their own usage report rather than a single product or pricing issue.
- **Upgrades rose at the same time.** The same report showed some teams that they were at or over their seat limit, so upgrades were also above their usual weekly level.
- **No revenue damage in the week.** Paid MRR and total paid seats both ended the week slightly higher than the week before. Downgrades and upgrades roughly offset each other, and pricing per seat did not change (it is fixed for the whole period).
- **Holiday timing.** Changes were spread across the whole week, including 2024-12-24 to 2024-12-26, because many admins handled year-end admin tasks during the quieter holiday days.

## How to interpret related anomalies

A spike in downgrades (and, to a lesser extent, upgrades) during the week of 2024-12-23 and the first week of January 2025 should be attributed to this self-serve plan review window, not to product dissatisfaction or a competitor. The right follow-up metric is net MRR change across December and January, not the raw downgrade count.

This program does not explain downgrades in earlier December weeks, since it had not started yet. It also does not explain churn: cancelling a subscription still required contacting support during the window.

## Status

Self-serve plan change window closed 2025-01-10. Customer Success will compare net MRR for reviewed accounts against the prior year in the Q1 2025 business review.
