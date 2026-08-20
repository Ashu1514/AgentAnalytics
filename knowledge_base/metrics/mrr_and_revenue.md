---
doc_type: metric_glossary
title: MRR and Revenue Movement
related_fields: [mrr_amount, arr_amount, upgrade_flag, downgrade_flag, churn_flag, seats]
---

## Overview

Monthly Recurring Revenue (MRR) is RavenStack's core revenue metric: the normalized monthly value of all active subscriptions at a point in time. Annual Recurring Revenue (ARR) is simply MRR × 12 and is used for higher-level reporting; it carries no independent signal beyond MRR. Any anomaly-detection reasoning about revenue should start from MRR movement, not raw ARR, since ARR is a derived scaling of the same underlying number.

MRR itself is a stock (a snapshot value at a point in time), but the more useful signal for anomaly detection is the *flow* — how MRR changed between periods and why. That "why" always decomposes into one of five standard movement types.

## The five MRR movement types

| Movement | What it means | How it shows up in RavenStack fields |
|---|---|---|
| New business | A new paying account starts a subscription | New row in `subscriptions` with `is_trial = false`, previously no paid history |
| Expansion | An existing paying account's `mrr_amount` increases | `upgrade_flag = true` (tier change) and/or an increase in `seats` |
| Contraction | An existing paying account's `mrr_amount` decreases without full cancellation | `downgrade_flag = true` and/or a decrease in `seats` |
| Churn | An account cancels entirely | `churn_flag = true`; full `mrr_amount` is lost |
| Reactivation | A previously churned account starts paying again | An account with a prior `churn_flag = true` history gains a new active subscription |

Every week-over-week MRR delta at RavenStack should, in principle, be fully explained by summing these five movement types across all accounts. If a reported MRR delta doesn't reconcile against the sum of new business + expansion − contraction − churn + reactivation, that's itself a data-quality anomaly worth flagging before looking for a business explanation.

## The fixed-pricing constraint

This is the single most important constraint to hold onto when reasoning about MRR anomalies: **per-seat pricing at RavenStack is fixed and has never changed** — Basic is $19/seat, Pro is $49/seat, Enterprise is $199/seat, for every account, at all times in this dataset. There is no pricing-change event type and no historical pricing table to check.

Practically, this means an `mrr_amount` change can *only* come from one of three sources:
1. A change in `seats` on an existing subscription
2. A change in `plan_tier` (captured via `upgrade_flag` / `downgrade_flag`)
3. Accounts entering or leaving the paying base (new business, churn, reactivation)

If an explanation for an MRR anomaly implicitly or explicitly invokes a price change ("they raised prices," "a discount expired," "list price went up"), that explanation is wrong for this dataset and should be discarded in favor of a seats/tier/account-count explanation.

## Worked example

Suppose Pro-tier MRR rose by $4,900 in a given week. At $49/seat, that's consistent with roughly 100 net new Pro seats — which could be 100 seats added across existing Pro accounts (expansion), 100 seats arriving via new Pro accounts (new business), or some mix, offset by any contraction/churn elsewhere in the Pro tier. The `upgrade_flag`/`downgrade_flag`/`seats` fields on the underlying `subscriptions` rows are what let you distinguish these cases rather than guessing from the aggregate number alone.

## Related docs

- [[plan_tier_and_seats]] for how tier and seat count combine into `mrr_amount`
- [[churn_and_reasons]] for what happens on the churn side of this ledger
- [[trial_and_conversion]] for how new business originates from the trial funnel

