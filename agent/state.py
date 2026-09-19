import operator
from typing import Annotated, Any, TypedDict


class AgentState(TypedDict, total=False):
    # inputs
    run_id: str
    week_start: str
    out_dir: str
    send_email: bool

    # detection
    all_anomalies: list[dict]
    anomaly_groups: list[dict]     # investigated sequentially (v1, no Send fan-out)
    current: int                   # index into anomaly_groups

    # per-anomaly loop state (reset after each anomaly)
    attempt: int                   # hypotheses built so far for the current anomaly
    hypothesis: dict | None
    retrieved: list[dict]          # docs accumulated across attempts
    critique: dict | None
    attempts_log: list[dict]

    # outputs
    investigations: list[dict]
    report: dict
    email: dict

    # progress log: the reducer APPENDS instead of overwriting
    trace: Annotated[list[dict], operator.add]
    error: Any
