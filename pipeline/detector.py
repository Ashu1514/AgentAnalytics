"""Deterministic anomaly detector. No LLM.

For a target week, every metric is compared to three baselines:
  last_month    mean of the previous 4 weeks
  last_6_months mean + std of the previous 26 weeks  -> z-score (the gate)
  year_ago      mean of weeks t-53..t-51 (3-week window smooths weekly noise)

A metric is flagged when |z| >= Z_THRESHOLD AND the % deviation vs the 6-month
mean is >= MIN_PCT (z alone over-fires on near-constant series; % alone
over-fires on noisy low-count series). Requires >= MIN_HISTORY weeks.

Run:  python -m pipeline.detector 2024-12-09
"""
import sqlite3
import sys
from contextlib import closing

import numpy as np
import pandas as pd

from config import RAVENSTACK_DB
from pipeline.rollups import METRICS

Z_THRESHOLD = 3.0
MIN_PCT = 0.15
MIN_HISTORY = 12


def load_weekly() -> pd.DataFrame:
    with closing(sqlite3.connect(RAVENSTACK_DB)) as conn:
        return pd.read_sql("SELECT * FROM weekly_metrics ORDER BY week_start", conn)


def load_breakdown(metric: str, week_start: str, n_baseline_weeks: int = 26) -> list[dict]:
    """Per-segment value this week vs the trailing-mean of that segment."""
    with closing(sqlite3.connect(RAVENSTACK_DB)) as conn:
        bd = pd.read_sql("SELECT * FROM weekly_breakdowns WHERE metric = ?", conn, params=(metric,))
    if bd.empty:
        return []
    weeks = sorted(bd.week_start.unique())
    if week_start not in weeks:
        return []
    i = weeks.index(week_start)
    base_weeks = weeks[max(0, i - n_baseline_weeks):i]
    out = []
    for dim, g in bd.groupby("dimension"):
        piv = g.pivot_table(index="week_start", columns="segment", values="value", aggfunc="sum")
        piv = piv.reindex(weeks)
        # count-like metrics: a missing segment means zero; rate-like: leave NaN
        if not any(k in metric for k in ("rate", "usage")):
            piv = piv.fillna(0)
        for seg in piv.columns:
            cur = piv.loc[week_start, seg]
            base = piv.loc[base_weeks, seg].mean()
            if pd.isna(cur) and pd.isna(base):
                continue
            out.append({"dimension": dim, "segment": seg,
                        "this_week": None if pd.isna(cur) else round(float(cur), 4),
                        "baseline_26w_mean": None if pd.isna(base) else round(float(base), 4)})
    return out


def _pct(cur, base):
    if base is None or pd.isna(base) or base == 0:
        return None
    return (cur - base) / abs(base)


def detect(week_start: str, weekly: pd.DataFrame | None = None) -> list[dict]:
    weekly = load_weekly() if weekly is None else weekly
    weeks = weekly.week_start.tolist()
    if week_start not in weeks:
        raise ValueError(f"{week_start} is not a week_start in weekly_metrics "
                         f"(range {weeks[0]}..{weeks[-1]}, Mondays only)")
    i = weeks.index(week_start)
    anomalies = []
    for metric, (label, theme) in METRICS.items():
        s = weekly[metric].astype(float)
        cur = s.iloc[i]
        hist6 = s.iloc[max(0, i - 26):i].dropna()
        if pd.isna(cur) or len(hist6) < MIN_HISTORY:
            continue
        mean6, std6 = hist6.mean(), hist6.std(ddof=1)
        z = (cur - mean6) / std6 if std6 and std6 > 0 else 0.0
        pct6 = _pct(cur, mean6)
        last_month = s.iloc[max(0, i - 4):i].mean()
        year_ago = s.iloc[i - 53:i - 50].mean() if i >= 53 else None

        if abs(z) >= Z_THRESHOLD and pct6 is not None and abs(pct6) >= MIN_PCT:
            anomalies.append({
                "metric": metric, "label": label, "theme": theme,
                "week_start": week_start,
                "value": round(float(cur), 4),
                "direction": "up" if cur > mean6 else "down",
                "z_score": round(float(z), 2),
                "severity": round(abs(float(z)), 2),
                "baselines": {
                    "last_month_mean": round(float(last_month), 4),
                    "pct_vs_last_month": _round(_pct(cur, last_month)),
                    "last_6_months_mean": round(float(mean6), 4),
                    "last_6_months_std": round(float(std6), 4),
                    "pct_vs_last_6_months": _round(pct6),
                    # explicit multiple so the LLM never converts % to "Nx" itself
                    "ratio_vs_last_6_months": _round(cur / mean6, 2) if mean6 else None,
                    "year_ago_mean": _round(year_ago),
                    "pct_vs_year_ago": _round(_pct(cur, year_ago)) if year_ago is not None else None,
                },
            })
    return sorted(anomalies, key=lambda a: -a["severity"])


def group_anomalies(anomalies: list[dict]) -> list[dict]:
    """Correlated flags (e.g. an outage moves tickets, escalations AND satisfaction)
    share one root cause, so they are investigated together, grouped by theme.
    The highest-severity metric in a group is its `primary`."""
    groups: dict[str, dict] = {}
    for a in anomalies:  # already sorted by severity, so first seen = primary
        g = groups.setdefault(a["theme"], {"theme": a["theme"], "week_start": a["week_start"],
                                            "primary": a, "members": []})
        g["members"].append(a)
    out = list(groups.values())
    for g in out:
        g["severity"] = g["primary"]["severity"]
        g["id"] = f'{g["week_start"]}:{g["theme"]}'
    return sorted(out, key=lambda g: -g["severity"])


def _round(x, n=4):
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), n)


if __name__ == "__main__":
    import json
    wk = sys.argv[1] if len(sys.argv) > 1 else "2024-12-09"
    print(json.dumps(detect(wk), indent=2))
