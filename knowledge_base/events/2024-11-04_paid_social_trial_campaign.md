---
doc_type: business_event
title: Paid Social Free-Trial Campaign Launch
related_fields: [referral_source, is_trial, new_signups, new_trial_signups, feature_usage]
date: 2024-11-04
synthetic_injection: A
---

## What happened

On Monday 2024-11-04 the growth team launched a paid social campaign ("Try RavenStack free for 14 days") across two ad networks, targeting a broad "small team productivity" audience instead of the usual developer-tool lookalike audiences. The campaign ran Monday to Friday of that week with a front-loaded budget, then was paused on 2024-11-08 pending a performance review.

Every signup from the campaign arrived with `referral_source = ads`, on the Basic tier, as a trial (`is_trial = true`), almost always with 1 to 3 seats.

## Observed impact

- New account signups and new trial signups for the week of 2024-11-04 were several times the normal weekly volume. Almost all of the excess came from the `ads` channel; organic, event and partner signups were roughly at their usual level.
- Active trial accounts and trial share of the active base rose correspondingly.
- **Engagement from the campaign cohort was very low.** About two-thirds of the campaign accounts never used a single feature after signup, and those who did used one feature once, for less than two minutes. The post-campaign review classified the cohort as low-intent leads: high volume, little product activation.
- No change to paid MRR in the week itself. Trials carry $0 MRR, so any revenue effect would show up only if (and when) these trials convert, which the review judged unlikely given the engagement levels.

## How to interpret related anomalies

A spike in trial signups from `ads` during or just after this week should be attributed to this campaign, not to organic demand growth. A drop in "feature usage per new account" in the following weeks is the expected trailing effect of a large low-engagement cohort diluting the new-account base. Conversion-rate metrics for the November 2024 trial cohort will look worse than usual for the same reason.

## Status

Campaign paused 2024-11-08. Growth team decided not to relaunch with broad targeting.
