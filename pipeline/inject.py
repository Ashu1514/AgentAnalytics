"""Synthetic anomaly injection.

The raw Kaggle tables (ravenstack_*) are never modified. This script copies
them into work_* tables and adds synthetic rows (ids contain 'SYN') for a small
number of deliberately chosen incidents. Rollups read from work_*, so every
downstream number (and every drill-down breakdown) is consistent with the
injected incident.

Each injection is ground truth for testing the agent:
  * A + B have matching business_event docs in knowledge_base/events/,
    so the agent SHOULD find and cite the cause.
  * C has NO business_event doc on purpose. The agent should mark it
    "cause unconfirmed" instead of bluffing a reason from glossary docs.

Run:  python -m pipeline.inject
"""
import sqlite3
from contextlib import closing

import numpy as np
import pandas as pd

from config import RAVENSTACK_DB

TABLES = ["accounts", "subscriptions", "feature_usage", "support_tickets", "churn_events"]
RNG = np.random.default_rng(42)  # deterministic: same injection every run

INJECTIONS = [
    {
        "id": "A",
        "week_start": "2024-11-04",
        "description": "Paid-ads campaign floods trial signups with low-engagement accounts",
        "has_event_doc": True,
    },
    {
        "id": "B",
        "week_start": "2024-12-09",
        "description": "API gateway outage: support ticket + feature error spike",
        "has_event_doc": True,
    },
    {
        "id": "C",
        "week_start": "2024-12-09",
        "description": "Cluster of Enterprise -> Pro downgrades (no explanatory doc, by design)",
        "has_event_doc": False,
    },
]


def _load(conn) -> dict[str, pd.DataFrame]:
    return {t: pd.read_sql(f"SELECT * FROM ravenstack_{t}", conn) for t in TABLES}


def _days(start: str, n_days: int, size: int) -> list[str]:
    base = pd.Timestamp(start)
    return [(base + pd.Timedelta(days=int(d))).strftime("%Y-%m-%d")
            for d in RNG.integers(0, n_days, size)]


def inject_ads_campaign(t: dict[str, pd.DataFrame]) -> None:
    """A: 30 extra trial signups from `ads`, Basic tier, 1-3 seats, almost no usage."""
    n = 30
    signup = _days("2024-11-04", 5, n)
    acc_ids = [f"A-SYN-ads-{i:02d}" for i in range(n)]
    sub_ids = [f"S-SYN-ads-{i:02d}" for i in range(n)]
    seats = RNG.integers(1, 4, n)
    t["accounts"] = pd.concat([t["accounts"], pd.DataFrame({
        "account_id": acc_ids, "account_name": [f"Company_SYN_ads_{i}" for i in range(n)],
        "industry": RNG.choice(["EdTech", "FinTech", "DevTools", "HealthTech", "Cybersecurity"], n),
        "country": RNG.choice(["US", "IN", "UK", "DE", "CA"], n),
        "signup_date": signup, "referral_source": "ads", "plan_tier": "Basic",
        "seats": seats, "is_trial": 1, "churn_flag": 0,
    })], ignore_index=True)
    t["subscriptions"] = pd.concat([t["subscriptions"], pd.DataFrame({
        "subscription_id": sub_ids, "account_id": acc_ids, "start_date": signup,
        "end_date": None, "plan_tier": "Basic", "seats": seats, "mrr_amount": 0,
        "arr_amount": 0, "is_trial": 1, "upgrade_flag": 0, "downgrade_flag": 0,
        "churn_flag": 0, "billing_frequency": "monthly", "auto_renew_flag": 0,
    })], ignore_index=True)
    # Low engagement: only 1/3 of them ever touch the product, once.
    k = n // 3
    t["feature_usage"] = pd.concat([t["feature_usage"], pd.DataFrame({
        "usage_id": [f"U-SYN-ads-{i:02d}" for i in range(k)], "subscription_id": sub_ids[:k],
        "usage_date": signup[:k], "feature_name": "feature_1", "usage_count": 1,
        "usage_duration_secs": RNG.integers(10, 90, k), "error_count": 0, "is_beta_feature": 0,
    })], ignore_index=True)


def _active_accounts_on(t, day: str) -> pd.DataFrame:
    s = t["subscriptions"].copy()
    s["start_date"] = pd.to_datetime(s["start_date"])
    s["end_date"] = pd.to_datetime(s["end_date"])
    d = pd.Timestamp(day)
    live = s[(s.start_date <= d) & (s.end_date.isna() | (s.end_date >= d)) & (s.is_trial == 0)]
    return live.sort_values("start_date").groupby("account_id").tail(1)


def inject_outage(t: dict[str, pd.DataFrame]) -> None:
    """B: 2024-12-10/11 outage. 70 urgent/high escalated tickets + error-heavy usage."""
    active = _active_accounts_on(t, "2024-12-10")
    n = 70
    accs = RNG.choice(active.account_id.values, n, replace=False)
    submitted = _days("2024-12-10", 2, n)
    res_hours = RNG.uniform(30, 72, n).round(1)
    closed = [(pd.Timestamp(s) + pd.Timedelta(hours=float(h))).strftime("%Y-%m-%d %H:%M:%S")
              for s, h in zip(submitted, res_hours)]
    t["support_tickets"] = pd.concat([t["support_tickets"], pd.DataFrame({
        "ticket_id": [f"T-SYN-out-{i:02d}" for i in range(n)], "account_id": accs,
        "submitted_at": submitted, "closed_at": closed, "resolution_time_hours": res_hours,
        "priority": RNG.choice(["urgent", "high"], n, p=[0.6, 0.4]),
        "first_response_time_minutes": RNG.integers(120, 400, n),
        "satisfaction_score": RNG.choice([1.0, 2.0], n), "escalation_flag": 1,
    })], ignore_index=True)
    m = 150
    subs = RNG.choice(active.subscription_id.values, m)
    t["feature_usage"] = pd.concat([t["feature_usage"], pd.DataFrame({
        "usage_id": [f"U-SYN-out-{i:03d}" for i in range(m)], "subscription_id": subs,
        "usage_date": _days("2024-12-10", 2, m),
        "feature_name": RNG.choice([f"feature_{i}" for i in range(1, 41)], m),
        "usage_count": RNG.integers(3, 12, m), "usage_duration_secs": RNG.integers(60, 900, m),
        "error_count": RNG.integers(4, 15, m), "is_beta_feature": 0,
    })], ignore_index=True)


def inject_enterprise_downgrades(t: dict[str, pd.DataFrame]) -> None:
    """C: 9 Enterprise accounts move to Pro during 2024-12-09 week. No doc explains why."""
    active = _active_accounts_on(t, "2024-12-08")
    ent = active[active.plan_tier == "Enterprise"].sort_values("seats", ascending=False).head(9)
    s = t["subscriptions"]
    new_rows = []
    for i, (_, row) in enumerate(ent.iterrows()):
        day = (pd.Timestamp("2024-12-09") + pd.Timedelta(days=i % 5)).strftime("%Y-%m-%d")
        prev_day = (pd.Timestamp(day) - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
        s.loc[s.subscription_id == row.subscription_id, "end_date"] = prev_day
        new_rows.append({
            "subscription_id": f"S-SYN-dg-{i:02d}", "account_id": row.account_id,
            "start_date": day, "end_date": None, "plan_tier": "Pro", "seats": int(row.seats),
            "mrr_amount": int(row.seats) * 49, "arr_amount": int(row.seats) * 49 * 12,
            "is_trial": 0, "upgrade_flag": 0, "downgrade_flag": 1, "churn_flag": 0,
            "billing_frequency": row.billing_frequency, "auto_renew_flag": 1,
        })
    t["subscriptions"] = pd.concat([s, pd.DataFrame(new_rows)], ignore_index=True)


def main() -> None:
    with closing(sqlite3.connect(RAVENSTACK_DB)) as conn:
        t = _load(conn)
        inject_ads_campaign(t)
        inject_outage(t)
        inject_enterprise_downgrades(t)
        for name, df in t.items():
            df.to_sql(f"work_{name}", conn, if_exists="replace", index=False)
            print(f"work_{name}: {len(df)} rows")
        pd.DataFrame(INJECTIONS).to_sql("synthetic_injections", conn, if_exists="replace", index=False)
        conn.commit()


if __name__ == "__main__":
    main()
