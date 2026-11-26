"""Chart tools. The LLM *chooses* which chart and parameters via a tool call
(see nodes.generate_chart); these functions do the deterministic drawing.
The LLM never generates plotting code or numbers itself."""
import functools
import threading
from pathlib import Path
from typing import Literal

import matplotlib

matplotlib.use("Agg")  # headless: runs inside FastAPI background tasks
import matplotlib.pyplot as plt
import pandas as pd
from langchain_core.tools import tool

from pipeline.detector import load_breakdown, load_weekly
from pipeline.rollups import METRICS

# Reference palette (dataviz skill), light surface: emails are light-first.
SURFACE, INK, INK2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
BLUE, ORANGE, BAND, CRITICAL = "#2a78d6", "#eb6834", "#cde2fb", "#d03b3b"

MetricName = Literal[tuple(METRICS)]  # type: ignore[valid-type]

# pyplot keeps global state and is not thread-safe. Both providers run in
# parallel threads, so drawing is serialised (it takes milliseconds).
_PLOT_LOCK = threading.Lock()


def _locked(fn):
    @functools.wraps(fn)
    def wrapper(*a, **kw):
        with _PLOT_LOCK:
            return fn(*a, **kw)
    return wrapper


def _style(ax, title):
    ax.set_facecolor(SURFACE)
    ax.figure.set_facecolor(SURFACE)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(GRID)
    ax.tick_params(colors=INK2, labelsize=8)
    ax.grid(axis="y", color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)
    ax.set_title(title, loc="left", color=INK, fontsize=11, fontweight="bold")


@_locked
def trend_chart(metric: str, week_start: str, out_dir: Path, weeks_back: int = 26,
                show_baseline_band: bool = True, compare_year_ago: bool = False) -> str:
    w = load_weekly()
    w["week_start"] = pd.to_datetime(w["week_start"])
    t = pd.Timestamp(week_start)
    i = w.index[w.week_start == t][0]
    win = w.iloc[max(0, i - weeks_back):i + 1]
    fig, ax = plt.subplots(figsize=(7.2, 3.2), dpi=150)
    _style(ax, METRICS[metric][0])

    if show_baseline_band:
        hist = w[metric].iloc[max(0, i - 26):i]
        m, s = hist.mean(), hist.std()
        ax.axhspan(m - 2 * s, m + 2 * s, color=BAND, alpha=0.6, lw=0, label="6-month mean ± 2σ")
        ax.axhline(m, color=BLUE, lw=0.8, ls=(0, (3, 3)), alpha=0.7)
    if compare_year_ago and i >= 52:
        ya = w.iloc[max(0, i - 52 - weeks_back):i - 51]
        ax.plot(ya.week_start + pd.Timedelta(weeks=52), ya[metric], color=ORANGE, lw=1.5, label="Year ago")
    ax.plot(win.week_start, win[metric], color=BLUE, lw=2, label="Weekly value")
    cur = w.loc[i, metric]
    ax.scatter([t], [cur], s=60, color=CRITICAL, zorder=5, edgecolor=SURFACE, linewidth=2)
    ax.annotate(f"{cur:,.3g}  (week of {week_start})", (t, cur), xytext=(-8, 8),
                textcoords="offset points", ha="right", fontsize=8, color=INK)
    ax.legend(frameon=False, fontsize=8, labelcolor=INK2, loc="upper left")
    fig.autofmt_xdate()
    fig.tight_layout()
    path = out_dir / f"trend_{metric}_{week_start}.png"
    fig.savefig(path, facecolor=SURFACE)
    plt.close(fig)
    return str(path)


@_locked
def breakdown_chart(metric: str, week_start: str, out_dir: Path, dimension: str) -> str:
    rows = [r for r in load_breakdown(metric, week_start) if r["dimension"] == dimension]
    if not rows:
        raise ValueError(f"No breakdown for {metric} by {dimension}")
    df = pd.DataFrame(rows).fillna(0)
    # keep the chart readable: top 8 segments by the larger of this week / baseline
    df = df.assign(_k=df[["this_week", "baseline_26w_mean"]].max(axis=1)).nlargest(8, "_k")
    df = df.sort_values("this_week", ascending=True)
    fig, ax = plt.subplots(figsize=(7.2, 0.45 * len(df) + 1.2), dpi=150)
    _style(ax, f"{METRICS[metric][0]} by {dimension.replace('_', ' ')}")
    y = range(len(df))
    h = 0.38
    ax.barh([v + h / 2 for v in y], df.this_week, height=h - 0.04, color=BLUE, label=f"Week of {week_start}")
    ax.barh([v - h / 2 for v in y], df.baseline_26w_mean, height=h - 0.04, color=ORANGE, label="26-week average")
    ax.set_yticks(list(y), df.segment, color=INK2)
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", color=GRID, linewidth=0.6)
    ax.legend(frameon=False, fontsize=8, labelcolor=INK2, loc="lower right")
    fig.tight_layout()
    path = out_dir / f"breakdown_{metric}_{dimension}_{week_start}.png"
    fig.savefig(path, facecolor=SURFACE)
    plt.close(fig)
    return str(path)


# ---- Tool schemas the LLM sees. Execution happens in nodes.generate_chart,
# which injects week_start/out_dir (the model shouldn't control file paths).
@tool
def plot_metric_trend(metric: MetricName, weeks_back: int = 26,
                      show_baseline_band: bool = True, compare_year_ago: bool = False) -> str:
    """Line chart of one weekly metric up to the anomaly week, with the anomaly
    week highlighted. Use for 'how unusual is this week vs history'.
    weeks_back: 8-52. compare_year_ago overlays the same weeks one year earlier."""
    raise NotImplementedError  # executed by the graph node


@tool
def plot_segment_breakdown(metric: MetricName, dimension: str) -> str:
    """Horizontal bar chart: this week vs the 26-week average per segment of one
    dimension (e.g. new_signups by referral_source, downgrades by plan_tier).
    Use when one segment drives the anomaly. Only dimensions listed in the
    anomaly's breakdown evidence are valid."""
    raise NotImplementedError


CHART_TOOLS = [plot_metric_trend, plot_segment_breakdown]
