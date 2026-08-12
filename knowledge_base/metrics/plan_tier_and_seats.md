---
doc_type: metric_glossary
title: Plan Tiers and Seats
related_fields: [plan_tier, seats, mrr_amount]
---

## Overview

RavenStack sells three plan tiers — Basic, Pro, and Enterprise — that bundle increasing functionality and support with increasing per-seat price. Tier and seat count together fully determine a subscription's `mrr_amount`; there is no other variable involved. This document covers what each tier represents, the fixed-pricing constraint that governs all revenue math, and why seat count specifically is one of the most useful organic-growth signals available in this dataset.

## The three tiers

| Tier | Price / seat | Typical customer profile |
|---|---|---|
| Basic | $19 | Small teams, early adopters, price-sensitive buyers |
| Pro | $49 | Mid-market teams needing more capability and workflow depth |
| Enterprise | $199 | Larger organizations needing advanced features, higher support tiers, and larger deployments |

Tier is generally correlated with account sophistication and organizational size, though it's a correlation, not a hard rule — a small team with heavy needs can land on Enterprise, and a large but simple deployment can stay on Basic.

## The fixed-pricing constraint

This is a hard, unconditional constraint on the dataset: **per-seat pricing never varies**, by account, by time, or by any other factor. Basic is always $19/seat, Pro is always $49/seat, Enterprise is always $199/seat, for the full history of this data. There are no discounts, no grandfathered legacy prices, and no price changes to account for.

The direct consequence: `mrr_amount` for any subscription is fully and exactly explained by two variables — `plan_tier` (which fixes the per-seat rate) and `seats` (the count at that rate). If `mrr_amount` for an account doesn't equal `seats × tier_rate`, that's a data-integrity issue, not a pricing exception. Any narrative that explains an MRR anomaly via a price change, discount, or promotion should be rejected outright for this dataset — the only valid explanations are seat-count change, tier change, or accounts entering/leaving.

## Seat expansion and contraction as a growth signal

**Seat expansion** — an increase in `seats` on an existing subscription with no tier change — is one of the cleanest organic growth signals in the data. It means an existing customer is adding users under their current plan, which typically reflects genuine increased usage or headcount at the customer, without any packaging or pricing intervention from RavenStack. Unlike a tier upgrade (which can be prompted by feature gating or sales outreach), seat growth within a tier is closer to a pure demand signal.

**Seat contraction** — a decrease in `seats` without a tier change — is correspondingly a leading indicator worth watching closely. It often precedes a downgrade or full churn event, since reduced seat usage typically reflects reduced organizational engagement or budget pressure before a customer formally acts on it.

**Worked example:** an Enterprise account moving from 40 to 55 seats adds 15 × $199 = $2,985 in MRR — pure expansion, attributable entirely to seats, with the tier rate untouched.

## Distinguishing seat-level from tier-level movement

Seat-count change within a tier and `upgrade_flag`/`downgrade_flag` tier changes both roll up into the same net MRR delta, but they represent different customer behaviors and should be treated as distinct signals during anomaly analysis: seat movement reflects usage/headcount, while tier movement reflects a packaging or needs-based decision. Always check both fields before concluding which is driving an observed MRR change.

## Related docs

- [[mrr_and_revenue]] for how tier/seat changes map to the five MRR movement types
- [[churn_and_reasons]] for what happens when seat contraction progresses to full churn
