"""LangGraph nodes. Each node takes the full state and returns a *partial*
update; LangGraph merges it. Deterministic nodes (load/detect/retrieve/email)
never call an LLM, and LLM nodes always return validated structured output.

Anti-bluffing is enforced in code, not just in prompts:
  * a critique that says `sufficient` but cites no retrieved doc is downgraded
  * citations in the final report are filtered to docs the critic accepted
  * an unconfirmed anomaly's `why` is forced to carry the 'cause unconfirmed' label
  * on AWS Bedrock, a managed Guardrail contextual-grounding check scores every
    finding against its source data and documents (agent/guardrail.py)

Provider-agnostic: nodes never name a vendor. The run's provider ("openai" or
"bedrock") arrives in config["configurable"]["provider"] and providers.py
builds the matching chat model / embeddings / collection.
"""
import datetime as dt
import json
import time
from pathlib import Path

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig

from agent.charts import CHART_TOOLS, breakdown_chart, trend_chart
from agent.schemas import Hypothesis, Report, RetrievalCritique
from agent.state import AgentState
from config import MAX_ANOMALIES, MAX_RETRIES
from pipeline.detector import detect, group_anomalies, load_breakdown, load_weekly
from providers import chat_model, tool_choice_any
from rag.retriever import retrieve

UNCONFIRMED = "Cause unconfirmed, needs manual investigation."

DOMAIN_FACTS = """Known facts about RavenStack data (verified, do not contradict):
- Pricing is fixed for the whole period (Basic $19, Pro $49, Enterprise $199 per seat). Revenue never moves because of a price change; only seats, plan-tier mix, or account count.
- `is_beta_feature` is noise, not a feature-launch signal. Feature launches are not detectable.
- Churn reason_code has no historic seasonal spike; a Q4 rise in raw churn counts was explained by a larger active base.
- Trials carry $0 MRR."""

def provider_of(config: RunnableConfig | None) -> str:
    return ((config or {}).get("configurable") or {}).get("provider", "openai")


def _usage(raw, provider: str, started: float) -> dict:
    """Latency + token counts per LLM call, so providers can be compared run by run."""
    u = getattr(raw, "usage_metadata", None) or {}
    return {"provider": provider, "ms": round((time.perf_counter() - started) * 1000),
            "tokens_in": u.get("input_tokens"), "tokens_out": u.get("output_tokens")}


def ask(schema, msgs, config: RunnableConfig | None):
    """Structured-output call on the run's provider. Returns (parsed, usage)."""
    p = provider_of(config)
    t = time.perf_counter()
    for tries in (1, 2):  # smaller models occasionally return unparseable output: retry once
        out = chat_model(p).with_structured_output(schema, include_raw=True).invoke(msgs)
        if out.get("parsed") is not None:
            usage = _usage(out["raw"], p, t)
            usage["retried"] = tries > 1
            return out["parsed"], usage
    raise ValueError(f"{schema.__name__}: model output did not parse twice ({out.get('parsing_error')})")


def _ev(node: str, msg: str, state: AgentState | None = None, **extra) -> list[dict]:
    e = {"ts": dt.datetime.now().isoformat(timespec="seconds"), "node": node, "message": msg}
    if state and state.get("anomaly_groups") and state.get("current", 0) < len(state["anomaly_groups"]):
        e["anomaly"] = state["anomaly_groups"][state["current"]]["id"]
        e["attempt"] = state.get("attempt", 0)
    e.update(extra)
    return [e]


def _anomaly_brief(g: dict) -> str:
    members = [{k: m[k] for k in ("metric", "label", "value", "direction", "z_score", "baselines")}
               for m in g["members"]]
    return json.dumps({"week_start": g["week_start"], "theme": g["theme"],
                       "anomalous_metrics": members, "segment_breakdowns": g["evidence"]}, indent=1)


def _docs_block(docs: list[dict]) -> str:
    return "\n\n".join(
        f"<doc slug=\"{d['slug']}\" type=\"{d['doc_type']}\" date=\"{d.get('date') or ''}\" "
        f"season=\"{d.get('season') or ''}\" title=\"{d['title']}\">\n{d['content']}\n</doc>" for d in docs)


# ---------------------------------------------------------------- deterministic
def load_data(state: AgentState) -> dict:
    weekly = load_weekly()
    weeks = set(weekly.week_start)
    if state["week_start"] not in weeks:
        raise ValueError(f"week_start {state['week_start']} not in weekly_metrics "
                         f"({min(weeks)}..{max(weeks)}, Mondays)")
    return {"trace": _ev("load_data", f"Loaded {len(weekly)} weekly rollups")}


def detect_anomalies(state: AgentState) -> dict:
    wk = state["week_start"]
    anomalies = detect(wk)
    groups = group_anomalies(anomalies)
    skipped = groups[MAX_ANOMALIES:]
    groups = groups[:MAX_ANOMALIES]
    for g in groups:
        g["evidence"] = {m["metric"]: load_breakdown(m["metric"], wk) for m in g["members"]}
    msg = f"{len(anomalies)} anomalous metrics in {len(groups)} groups"
    if skipped:
        msg += f" ({len(skipped)} lower-severity groups skipped, cap {MAX_ANOMALIES})"
    return {"all_anomalies": anomalies, "anomaly_groups": groups, "current": 0,
            "attempt": 0, "attempts_log": [], "retrieved": [], "investigations": [],
            "trace": _ev("detect_anomalies", msg)}


def retrieve_context(state: AgentState, config: RunnableConfig) -> dict:
    h = state["hypothesis"]
    docs = retrieve(h["query"], state["week_start"], h["doc_types"], provider=provider_of(config))
    merged = {d["slug"]: d for d in state.get("retrieved", [])}
    new = [d["slug"] for d in docs if d["slug"] not in merged]
    for d in docs:
        if d["slug"] not in merged or d["score"] > merged[d["slug"]]["score"]:
            merged[d["slug"]] = d
    return {"retrieved": list(merged.values()),
            "trace": _ev("retrieve_context", f"{len(docs)} hits, {len(new)} new: {new}", state)}


# ---------------------------------------------------------------- LLM nodes
def build_hypothesis(state: AgentState, config: RunnableConfig) -> dict:
    g = state["anomaly_groups"][state["current"]]
    attempt = state.get("attempt", 0) + 1
    history = ""
    if state.get("attempts_log"):
        history = "\n\nPrevious attempts for THIS anomaly were judged insufficient:\n" + "\n".join(
            f"- query: {a['query']!r} -> critic: {a['critique']['reasoning']} "
            f"(suggested next query: {a['critique'].get('refined_query')!r})" for a in state["attempts_log"])
        history += "\nBuild a genuinely different hypothesis or angle, guided by the critic's suggestion."
    msgs = [
        SystemMessage(content=(
            "You are a SaaS business analyst investigating one weekly metric anomaly. Turn it into a "
            "hypothesis about the root cause and a knowledge-base search query. The knowledge base holds "
            "dated business_event incident records, seasonal_pattern notes, and metric_glossary definitions. "
            "Include business_event whenever you are looking for a specific cause this week. "
            "The query goes to a semantic vector search (date filtering is applied automatically): write it "
            "as one natural-language sentence describing the suspected cause, no boolean operators, no "
            "field names, no dates.\n\n" + DOMAIN_FACTS)),
        HumanMessage(content=f"Anomaly (attempt {attempt}):\n{_anomaly_brief(g)}{history}"),
    ]
    h, usage = ask(Hypothesis, msgs, config)
    return {"hypothesis": h.model_dump(), "attempt": attempt,
            "trace": _ev("build_hypothesis", f"query={h.query!r} types={h.doc_types}",
                         {**state, "attempt": attempt}, llm=usage)}


def self_critique(state: AgentState, config: RunnableConfig) -> dict:
    g = state["anomaly_groups"][state["current"]]
    docs = state["retrieved"]
    msgs = [
        SystemMessage(content=(
            "You are a strict reviewer checking whether retrieved documents EXPLAIN a metric anomaly. "
            "Rules:\n"
            "1. `sufficient` = true only if a document names a specific cause whose date/timing, affected "
            "metric(s) and direction all match this anomaly, and the segment breakdown is consistent with it.\n"
            "2. Glossary definitions describe mechanics (what a downgrade is), not causes (why downgrades "
            "spiked this week). Glossary docs alone are NEVER sufficient.\n"
            "3. A dated event near the week that does not address this metric, or explicitly says it does "
            "not explain it, does not count.\n"
            "4. Seasonal patterns that the doc itself says are unconfirmed in RavenStack data are not sufficient.\n"
            "5. If insufficient, propose a refined_query that tries a different angle than previous queries.\n\n"
            + DOMAIN_FACTS)),
        HumanMessage(content=(
            f"Anomaly:\n{_anomaly_brief(g)}\n\nCurrent hypothesis: {state['hypothesis']['rationale']}\n\n"
            f"Retrieved documents:\n{_docs_block(docs) or '(none)'}")),
    ]
    c, usage = ask(RetrievalCritique, msgs, config)
    crit = c.model_dump()
    valid = {d["slug"] for d in docs}
    crit["supporting_doc_slugs"] = [s for s in crit["supporting_doc_slugs"] if s in valid]
    if crit["sufficient"] and not crit["supporting_doc_slugs"]:
        crit["sufficient"] = False
        crit["reasoning"] += " [guard: marked insufficient because no retrieved doc was cited as support]"
    log = state.get("attempts_log", []) + [{
        "attempt": state["attempt"], "rationale": state["hypothesis"]["rationale"],
        "query": state["hypothesis"]["query"], "doc_types": state["hypothesis"]["doc_types"],
        "retrieved": [{"slug": d["slug"], "title": d["title"], "doc_type": d["doc_type"], "score": d["score"]}
                      for d in docs],
        "critique": crit}]
    return {"critique": crit, "attempts_log": log,
            "trace": _ev("self_critique", f"sufficient={crit['sufficient']} confidence={crit['confidence']}: "
                         f"{crit['reasoning'][:200]}", state, llm=usage)}


def generate_chart(state: AgentState, config: RunnableConfig) -> dict:
    """Agent-invoked tool call: the LLM picks chart type + params, code draws it."""
    g = state["anomaly_groups"][state["current"]]
    out_dir = Path(state["out_dir"])
    dims = sorted({f"{m}:{r['dimension']}" for m, rows in g["evidence"].items() for r in rows})
    msgs = [
        SystemMessage(content=("Pick 1-2 charts that best show leadership this anomaly. Usually one trend chart "
                               "for the primary metric, plus a segment breakdown if one segment clearly drives it. "
                               "Call the tools; do not answer in text.")),
        HumanMessage(content=f"Anomaly:\n{_anomaly_brief(g)}\n\nAvailable breakdowns (metric:dimension): {dims}"),
    ]
    charts, notes, usage = [], [], None
    p = provider_of(config)
    try:
        t = time.perf_counter()
        ai = chat_model(p).bind_tools(CHART_TOOLS, tool_choice=tool_choice_any(p)).invoke(msgs)
        usage = _usage(ai, p, t)
        calls = ai.tool_calls[:2]
    except Exception as e:  # tool-calling failure should not kill the investigation
        calls, notes = [], [f"tool selection failed: {e}"]
    for call in calls:
        a = call["args"]
        try:
            if call["name"] == "plot_metric_trend":
                p = trend_chart(a["metric"], state["week_start"], out_dir,
                                weeks_back=max(8, min(52, int(a.get("weeks_back", 26)))),
                                show_baseline_band=a.get("show_baseline_band", True),
                                compare_year_ago=a.get("compare_year_ago", False))
            else:
                p = breakdown_chart(a["metric"], state["week_start"], out_dir, a["dimension"])
            charts.append({"path": p, "tool": call["name"], "args": a})
        except Exception as e:
            notes.append(f"{call['name']}({a}) failed: {e}")
    if not charts:  # deterministic fallback
        p = trend_chart(g["primary"]["metric"], state["week_start"], out_dir)
        charts.append({"path": p, "tool": "fallback_trend", "args": {"metric": g["primary"]["metric"]}})

    crit = state["critique"]
    investigation = {
        "group": g,
        "status": "confirmed" if crit["sufficient"] else "unconfirmed",
        "attempts": state["attempts_log"],
        "final_critique": crit,
        "supporting_docs": [d for d in state["retrieved"] if d["slug"] in crit["supporting_doc_slugs"]],
        "charts": charts,
    }
    return {"investigations": state.get("investigations", []) + [investigation],
            "current": state["current"] + 1, "attempt": 0, "attempts_log": [], "retrieved": [],
            "hypothesis": None, "critique": None,
            "trace": _ev("generate_chart", f"{[c['tool'] for c in charts]} status={investigation['status']}"
                         + (f" notes={notes}" if notes else ""), state, llm=usage)}


def synthesize_report(state: AgentState, config: RunnableConfig) -> dict:
    invs = state.get("investigations", [])
    if not invs:
        report = {"summary_segments": [
            {"text": "No metric moved outside its normal range", "tone": "positive"},
            {"text": f" in the week of {state['week_start']}. No action needed.", "tone": "neutral"}],
            "findings": []}
        report["executive_summary"] = "".join(s["text"] for s in report["summary_segments"])
        report["week_start"] = state["week_start"]
        report.update(_run_meta(config))
        return {"report": report, "trace": _ev("synthesize_report", "no anomalies")}

    blocks = []
    for inv in invs:
        g = inv["group"]
        blocks.append(
            f"## Anomaly group_id={g['id']} status={inv['status'].upper()}\n{_anomaly_brief(g)}\n"
            f"Critic's final verdict: {inv['final_critique']['reasoning']}\n"
            f"Supporting documents (cite ONLY these slugs):\n{_docs_block(inv['supporting_docs']) or '(none)'}")
    msgs = [
        SystemMessage(content=(
            "Write the weekly anomaly report for RavenStack leadership. Be concise and factual.\n"
            "Grounding rules (strict):\n"
            "- `what_moved` uses only the numbers given in the anomaly data. For 'Nx' multiples use "
            "ratio_vs_last_6_months exactly; never derive a multiple from a pct field. Round sensibly "
            "(rates as %, counts as integers).\n"
            "- `why` uses only the supporting documents for that anomaly, cited by slug in `citations`.\n"
            f"- For status=UNCONFIRMED: `why` must start with '{UNCONFIRMED}', must NOT guess a cause, may "
            "say what the data shows (which segments moved) and what a human should check. citations = [].\n"
            "- Write one finding per anomaly group, using its group_id.\n"
            "Summary highlighting rules:\n"
            "- The summary is 3-5 full sentences and mentions EVERY finding (confirmed and unconfirmed), using "
            "only facts and numbers from the findings above.\n"
            "- Give positive/negative tone ONLY to short key facts (2-8 words, shaped like '<metric> up <N>x' or "
            "'<incident> resolved'). Full sentences and connective text are neutral. Aim for 2-5 toned segments.\n"
            "- Tone = real business impact given the evidence, not the direction of the number. Volume that the "
            "sources describe as low quality / low engagement is negative even if it went up. Unconfirmed causes "
            "and anything needing follow-up are negative.\n\n" + DOMAIN_FACTS)),
        HumanMessage(content=f"Week of {state['week_start']}\n\n" + "\n\n".join(blocks)),
    ]
    r, usage = ask(Report, msgs, config)
    report = r.model_dump()

    by_id = {inv["group"]["id"]: inv for inv in invs}
    fixed = []
    for f in report["findings"]:
        inv = by_id.get(f["group_id"])
        if not inv:
            continue
        allowed = {d["slug"] for d in inv["supporting_docs"]}
        if inv["status"] == "unconfirmed":
            f["citations"] = []
            if not f["why"].startswith(UNCONFIRMED):
                f["why"] = f"{UNCONFIRMED} {f['why']}"
        else:
            f["citations"] = [c for c in f["citations"] if c in allowed] or sorted(allowed)
        f["status"] = inv["status"]
        f["charts"] = inv["charts"]
        f["sources"] = [{"slug": d["slug"], "title": d["title"], "date": d.get("date"),
                         "doc_type": d["doc_type"]} for d in inv["supporting_docs"] if d["slug"] in f["citations"]]
        f["attempts"] = len(inv["attempts"])
        fixed.append(f)
    for gid, inv in by_id.items():  # LLM dropped a group -> deterministic stub, never silently lose one
        if gid not in {f["group_id"] for f in fixed}:
            p = inv["group"]["primary"]
            fixed.append({"group_id": gid, "headline": f"{p['label']} {p['direction']} (z={p['z_score']})",
                          "what_moved": json.dumps(p["baselines"]), "why": UNCONFIRMED,
                          "recommended_action": "Review manually.", "citations": [], "status": "unconfirmed",
                          "charts": inv["charts"], "sources": [], "attempts": len(inv["attempts"])})
    report["findings"] = fixed
    report["week_start"] = state["week_start"]
    report["summary_segments"] = _normalize_segments(report["summary_segments"])
    report["summary_warnings"] = _ungrounded_numbers(
        "".join(x["text"] for x in report["summary_segments"]),
        json.dumps([inv["group"] for inv in invs]) + json.dumps(fixed, default=str))
    report["executive_summary"] = "".join(s["text"] for s in report["summary_segments"])  # plain-text email part
    report.update(_run_meta(config))
    events = []
    if report["provider"] == "bedrock":
        from agent.guardrail import check_findings
        gr = check_findings(fixed, by_id)
        report["guardrail"] = gr
        if gr.get("enabled"):
            events = _ev("guardrail", gr["message"], llm={"provider": "bedrock", "ms": gr["ms"]})
    warn = f" WARNING ungrounded numbers in summary: {report['summary_warnings']}" if report["summary_warnings"] else ""
    return {"report": report, "trace": _ev("synthesize_report",
                                           f"{len(fixed)} findings, "
                                           f"{sum(f['status'] == 'confirmed' for f in fixed)} confirmed{warn}",
                                           llm=usage) + events}


def _run_meta(config: RunnableConfig | None) -> dict:
    from providers import profile
    p = profile(provider_of(config))
    return {"provider": p.name, "provider_label": p.label, "model": p.chat_model,
            "embedding_model": p.embedding_model}


def _ungrounded_numbers(summary: str, source: str) -> list[str]:
    """Numbers in the summary that appear nowhere in the anomaly data or the
    findings, a cheap tripwire for hallucinated figures. Logged, not fatal."""
    import re
    src = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", source)]
    src += [x * 100 for x in src if x < 1]          # 0.2215 in data -> "22.15%" in prose

    def grounded(n: str) -> bool:
        v = float(n)
        tol = max(0.5 * 10 ** -(len(n.split(".")[1]) if "." in n else 0), abs(v) * 0.02)
        return any(abs(v - x) <= tol for x in src)

    nums = re.findall(r"\d+(?:\.\d+)?", summary)
    return [n for n in nums if len(n) > 1 and not n.startswith("20") and not grounded(n)]


def _normalize_segments(segs: list[dict]) -> list[dict]:
    """LLMs are inconsistent about spaces at segment boundaries; fix them here
    and keep whitespace OUTSIDE highlighted spans."""
    out = []
    for seg in segs:
        text = seg["text"].strip()
        lead = len(text) - len(text.lstrip(".,;:!?"))
        if lead and seg["tone"] != "neutral":          # '; tickets up' -> neutral ';' + toned 'tickets up'
            out.append({"text": text[:lead], "tone": "neutral"})
            text = text[lead:].strip()
        if not text:
            continue
        if out and not text[0] in ".,;:!?)":
            out.append({"text": " ", "tone": "neutral"})
        out.append({"text": text, "tone": seg["tone"]})
    return out


def send_email(state: AgentState) -> dict:
    from delivery.email import deliver
    result = deliver(state["report"], Path(state["out_dir"]), send=state.get("send_email", True))
    return {"email": result, "trace": _ev("send_email", result["status"])}


# ---------------------------------------------------------------- routing
def route_after_detect(state: AgentState) -> str:
    return "build_hypothesis" if state["anomaly_groups"] else "synthesize_report"


def route_after_critique(state: AgentState) -> str:
    if state["critique"]["sufficient"]:
        return "generate_chart"
    if state["attempt"] <= MAX_RETRIES:   # attempt 1 + MAX_RETRIES retries
        return "build_hypothesis"
    return "generate_chart"                # give up: recorded as unconfirmed


def route_after_chart(state: AgentState) -> str:
    return "build_hypothesis" if state["current"] < len(state["anomaly_groups"]) else "synthesize_report"
