"""Weekly rollups from the work_* tables (raw + synthetic injections).

Weeks are Monday-start. Two kinds of metric:
  * stock  (point-in-time at week end): MRR, active accounts, seats, trial share.
    Uses an as-of join: for each account, the latest subscription with
    start_date <= week_end AND (end_date IS NULL OR end_date >= week_start).
  * flow   (events inside the week): signups, upgrades, churn, tickets, usage.

Outputs two tables in RavenStack.db:
  weekly_metrics     one row per week, one column per metric
  weekly_breakdowns  long format (week, metric, dimension, segment, value),
                     used by the agent as data evidence for drill-down.

Run:  python -m pipeline.rollups
"""
import sqlite3
from contextlib import closing

import numpy as np
import pandas as pd

from config import RAVENSTACK_DB

# Human-readable metadata used by the detector, agent prompts and charts.
METRICS = {
    "mrr":                    ("MRR (USD)", "revenue"),
    "active_paid_accounts":   ("Active paid accounts", "revenue"),
    "active_trial_accounts":  ("Active trial accounts", "trial"),
    "trial_share":            ("Trial share of active accounts", "trial"),
    "paid_seats":             ("Paid seats", "revenue"),
    "new_signups":            ("New account signups", "acquisition"),
    "new_trial_signups":      ("New trial signups", "acquisition"),
    "new_account_usage":      ("Feature usage events per new account (signed up <= 4 weeks)", "acquisition"),
    "upgrades":               ("Subscription upgrades", "revenue"),
    "downgrades":             ("Subscription downgrades", "revenue"),
    "churn_events":           ("Churn events", "churn"),
    "churn_rate":             ("Churn rate (churn events / active paid accounts)", "churn"),
    "support_tickets":        ("Support tickets", "support"),
    "escalation_rate":        ("Ticket escalation rate", "support"),
    "avg_resolution_hours":   ("Avg ticket resolution time (hours)", "support"),
    "avg_satisfaction":       ("Avg support satisfaction score", "support"),
    "feature_error_rate":     ("Feature error rate (errors / usage count)", "usage"),
    "feature_usage_events":   ("Feature usage events", "usage"),
}


def load_work_tables(conn) -> dict[str, pd.DataFrame]:
    t = {name: pd.read_sql(f"SELECT * FROM work_{name}", conn)
         for name in ["accounts", "subscriptions", "feature_usage", "support_tickets", "churn_events"]}
    # Parse every date column explicitly (end_date silently stays a string otherwise).
    t["accounts"]["signup_date"] = pd.to_datetime(t["accounts"]["signup_date"])
    for c in ("start_date", "end_date"):
        t["subscriptions"][c] = pd.to_datetime(t["subscriptions"][c])
    t["feature_usage"]["usage_date"] = pd.to_datetime(t["feature_usage"]["usage_date"])
    t["support_tickets"]["submitted_at"] = pd.to_datetime(t["support_tickets"]["submitted_at"])
    t["churn_events"]["churn_date"] = pd.to_datetime(t["churn_events"]["churn_date"])
    return t


def asof_state(subs: pd.DataFrame, week_start, week_end) -> pd.DataFrame:
    """Point-in-time subscription state per account for the week."""
    live = subs[(subs.start_date <= week_end) &
                (subs.end_date.isna() | (subs.end_date >= week_start))]
    return live.sort_values(["start_date", "subscription_id"]).groupby("account_id").tail(1)


def _in(df, col, ws, we):
    return df[(df[col] >= ws) & (df[col] <= we + pd.Timedelta(hours=23, minutes=59))]


def build(conn) -> tuple[pd.DataFrame, pd.DataFrame]:
    t = load_work_tables(conn)
    acc, subs, usage, tix, churn = (t[k] for k in
                                    ["accounts", "subscriptions", "feature_usage", "support_tickets", "churn_events"])
    usage = usage.merge(subs[["subscription_id", "account_id"]], on="subscription_id", how="left")

    first_week = pd.Timestamp("2023-01-02")
    last_week = pd.Timestamp("2024-12-23")  # last full Mon-Sun week in the data
    rows, breakdowns = [], []

    for ws in pd.date_range(first_week, last_week, freq="7D"):
        we = ws + pd.Timedelta(days=6)
        wk = ws.strftime("%Y-%m-%d")
        state = asof_state(subs, ws, we)
        paid, trial = state[state.is_trial == 0], state[state.is_trial == 1]

        new_acc = _in(acc, "signup_date", ws, we)
        started = _in(subs, "start_date", ws, we)
        w_churn = _in(churn, "churn_date", ws, we)
        w_tix = _in(tix, "submitted_at", ws, we)
        w_use = _in(usage, "usage_date", ws, we)

        recent_ids = acc[(acc.signup_date > we - pd.Timedelta(days=28)) & (acc.signup_date <= we)].account_id
        recent_use = w_use[w_use.account_id.isin(recent_ids)]

        r = {
            "week_start": wk,
            "mrr": float(paid.mrr_amount.sum()),
            "active_paid_accounts": len(paid),
            "active_trial_accounts": len(trial),
            "trial_share": len(trial) / max(len(state), 1),
            "paid_seats": int(paid.seats.sum()),
            "new_signups": len(new_acc),
            "new_trial_signups": int(new_acc.is_trial.sum()),
            "new_account_usage": len(recent_use) / max(len(recent_ids), 1),
            "upgrades": int(started.upgrade_flag.sum()),
            "downgrades": int(started.downgrade_flag.sum()),
            "churn_events": len(w_churn),
            "churn_rate": len(w_churn) / max(len(paid), 1),
            "support_tickets": len(w_tix),
            "escalation_rate": float(w_tix.escalation_flag.mean()) if len(w_tix) else np.nan,
            "avg_resolution_hours": float(w_tix.resolution_time_hours.mean()) if len(w_tix) else np.nan,
            "avg_satisfaction": float(w_tix.satisfaction_score.mean()) if w_tix.satisfaction_score.notna().any() else np.nan,
            "feature_error_rate": float(w_use.error_count.sum() / max(w_use.usage_count.sum(), 1)),
            "feature_usage_events": len(w_use),
        }
        rows.append(r)

        def add(metric, dim, series):
            for seg, val in series.items():
                breakdowns.append({"week_start": wk, "metric": metric, "dimension": dim,
                                   "segment": str(seg), "value": float(val)})

        add("mrr", "plan_tier", paid.groupby("plan_tier").mrr_amount.sum())
        add("active_paid_accounts", "plan_tier", paid.groupby("plan_tier").size())
        add("paid_seats", "plan_tier", paid.groupby("plan_tier").seats.sum())
        add("new_signups", "referral_source", new_acc.groupby("referral_source").size())
        add("new_trial_signups", "referral_source", new_acc[new_acc.is_trial == 1].groupby("referral_source").size())
        add("new_signups", "plan_tier", new_acc.groupby("plan_tier").size())
        recent_acc = acc[acc.account_id.isin(recent_ids)]
        per_src = (recent_use.merge(acc[["account_id", "referral_source"]], on="account_id")
                   .groupby("referral_source").size() / recent_acc.groupby("referral_source").size())
        add("new_account_usage", "referral_source", per_src.fillna(0))
        add("upgrades", "to_plan_tier", started[started.upgrade_flag == 1].groupby("plan_tier").size())
        add("downgrades", "to_plan_tier", started[started.downgrade_flag == 1].groupby("plan_tier").size())
        add("churn_events", "reason_code", w_churn.groupby("reason_code").size())
        add("support_tickets", "priority", w_tix.groupby("priority").size())
        add("escalation_rate", "priority", w_tix.groupby("priority").escalation_flag.mean())
        add("feature_error_rate", "feature_name",
            (w_use.groupby("feature_name").error_count.sum() /
             w_use.groupby("feature_name").usage_count.sum().clip(lower=1)).nlargest(5))

    return pd.DataFrame(rows), pd.DataFrame(breakdowns)


def main() -> None:
    with closing(sqlite3.connect(RAVENSTACK_DB)) as conn:
        weekly, bd = build(conn)
        weekly.to_sql("weekly_metrics", conn, if_exists="replace", index=False)
        bd.to_sql("weekly_breakdowns", conn, if_exists="replace", index=False)
        conn.commit()
    print(f"weekly_metrics: {len(weekly)} weeks, weekly_breakdowns: {len(bd)} rows")
    print(weekly.tail(4).T.to_string())


if __name__ == "__main__":
    main()
