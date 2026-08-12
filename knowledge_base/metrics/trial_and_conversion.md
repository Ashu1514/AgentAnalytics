---
doc_type: metric_glossary
title: Trials and Conversion
related_fields: [is_trial, churn_flag]
---

## Overview

A trial is a time-boxed period during which an account uses RavenStack without a paid commitment, represented by `is_trial = true` on the `accounts` and `subscriptions` tables. Trials exist to let prospective customers validate product fit before paying, and functionally they act as the top of RavenStack's revenue funnel: every paid account either passed through a trial and converted, or entered as new business without one. From an anomaly-detection standpoint, the trial population is the leading indicator for new-business MRR one to a few weeks out — a shift in trial volume or trial quality this week is a plausible explanation for a new-business MRR shift a few weeks later, not immediately.

## Definition and mechanics

An account is "in trial" while `is_trial = true`. Conversion happens when the account transitions to a paid subscription and `is_trial` flips to `false` with an active, billed `mrr_amount`. An account that never converts simply lapses — no explicit "trial failed" flag exists; the absence of a conversion within the trial window is itself the signal. Trials that convert and later cancel still count as historical conversions; `churn_flag` on the resulting subscription is a separate, later event and should not be netted against the original conversion when measuring trial funnel health.

## Industry benchmarks (context only)

Trial-to-paid conversion rates vary widely by product category, trial structure, and how much friction is placed in front of the trial:

| Trial structure | Typical conversion range |
|---|---|
| Opt-in, no credit card required | ~15–25% |
| Credit-card-required trial | often 50%+ |
| Freemium-to-paid (no formal trial end) | typically single digits, measured over a longer window |

These figures are provided as general orientation only — they are not RavenStack-specific and should not be used as the bar RavenStack is expected to clear.

## RavenStack's own baseline

RavenStack's confirmed, real conversion rate is **403 of 500 trial accounts, or ~80.6%** — materially above typical self-serve benchmarks, closer to a credit-card-gated or high-touch trial motion. This is a genuine, verified transition in the data, not an artifact of the fields or a labeling quirk. It should be treated as RavenStack's actual baseline for judging any given week's conversion performance, rather than falling back to generic industry ranges above.

## How to use this in anomaly review

When a week's conversion count or rate looks unusual, compare it against the ~81% baseline, not against industry norms — a week converting at, say, 60% would represent a real, material shortfall for RavenStack even though it would look unremarkable against generic self-serve benchmarks. Conversely, small weekly fluctuations of a few percentage points around 81% are within the range of ordinary sampling noise given typical weekly trial cohort sizes, and shouldn't be over-interpreted as a funnel problem without corroborating signal (e.g., a drop in trial starts, a shift in referral-source mix, or a rise in support friction during the trial period).

## Related docs

- [[mrr_and_revenue]] for how a conversion becomes new-business MRR
- [[referral_source_and_lead_quality]] for how acquisition channel can affect trial quality and conversion likelihood
