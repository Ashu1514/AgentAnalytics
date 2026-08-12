---
doc_type: metric_glossary
title: Referral Source and Lead Quality
related_fields: [referral_source]
---

## Overview

`referral_source` on the `accounts` table captures how an account discovered RavenStack, with five possible values: `organic`, `ads`, `event`, `partner`, and `other`. This field is one of the few available proxies for lead intent at signup time, and it's useful in anomaly review whenever a metric shift (trial volume, conversion rate, early churn) appears to cluster within one acquisition channel rather than being spread evenly across the account base.

## The five sources

**Organic** — accounts arriving via search, word of mouth, or direct navigation, with no paid or event-driven prompt. These leads actively sought the product out, so they typically carry the highest intent of the five categories. Expect engagement and conversion to run above the account-wide average, and expect organic volume to move slowly and predictably absent an external event (press mention, viral moment) — a sudden spike or drop in organic volume is itself worth investigating as a standalone anomaly.

**Ads** — accounts acquired through paid search or paid social. Intent here is the most variable of the five categories, spanning genuinely high-intent searchers matched by good targeting down to low-intent accidental clicks. Because ads volume is directly controlled by spend and targeting decisions, week-over-week swings in ads-sourced signups are common and often explainable by campaign changes rather than any change in the market — treat ads-driven anomalies as lower-priority for "is something wrong with the product" investigation and higher-priority for "did marketing change something" investigation.

**Event** — accounts sourced from conferences, webinars, or field marketing. These leads typically arrive with existing context (a conversation, a live demo) and a warmer relationship than a cold digital touch, which tends to produce above-average engagement and conversion despite lower raw volume. Event-driven volume is inherently spiky — it clusters tightly around specific calendar dates — so a burst of event-sourced accounts in a single week is expected behavior, not an anomaly, if it lines up with a known event.

**Partner** — accounts referred through a partner or reseller relationship. A trusted third party made the introduction, so intent is generally high and these accounts often ramp and convert faster than average. Partner volume is usually low and lumpy (driven by individual partner relationships rather than a broad channel), so small partner accounts should be interpreted cautiously — a handful of accounts can swing the segment's aggregate stats substantially.

**Other** — a catch-all for anything that doesn't fit the four categories above. Composition here is heterogeneous by definition, so this bucket carries the least reliable signal for intent or quality. Treat `other`-driven shifts as lower-confidence and look for a more specific explanation before attributing a metric change to this segment.

## Using this field in anomaly triage

When a weekly anomaly correlates strongly with one `referral_source` value, weight the explanation accordingly: shifts concentrated in organic, event, or partner are more likely to reflect a genuine change in lead quality or market perception, while shifts concentrated in ads or other are more likely to reflect volume, spend, or classification effects rather than a change in underlying customer behavior.

## Related docs

- [[trial_and_conversion]] for how acquisition channel feeds into the trial funnel
