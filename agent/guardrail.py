"""AWS Bedrock Guardrails: a managed, model-independent grounding check.

Our own guards are code rules (cited slugs must be retrieved, numbers must
appear in the data, unconfirmed findings carry the label). The Guardrail adds a
second, independent opinion: Bedrock's *contextual grounding check* scores
each finding against the exact material it was supposed to come from.

    grounding_source = anomaly data + the supporting documents of that finding
    query            = "what moved and why" for that anomaly
    guard_content    = the finding text the LLM wrote

It returns two scores (0-1): GROUNDING (is the text supported by the source?)
and RELEVANCE (does it answer the query?). Below the guardrail's thresholds
the action is GUARDRAIL_INTERVENED.

Policy here: FLAG by default (the finding gets a visible "grounding check
failed" badge and a summary warning). With BEDROCK_GUARDRAIL_ENFORCE=true a
failed *confirmed* finding is downgraded to "cause unconfirmed" instead.
Unconfirmed findings are checked on `what_moved` and GROUNDING only: their
"cause unconfirmed" sentence is intentionally not in any source, and a text that
deliberately gives no cause scores low on RELEVANCE by design.

Create the guardrail once with:  python -m infra.bedrock_setup
"""
import os
import time

from providers import bedrock_runtime, guardrail_config

# Bedrock limits for contextual grounding (characters).
MAX_SOURCE, MAX_QUERY, MAX_CONTENT = 100_000, 1_000, 5_000


def _source_for(inv: dict) -> str:
    from agent.nodes import _anomaly_brief
    docs = "\n\n".join(f"{d['title']}\n{d['content']}" for d in inv["supporting_docs"])
    return (_anomaly_brief(inv["group"]) + ("\n\n" + docs if docs else ""))[:MAX_SOURCE]


def _score(assessments: list[dict]) -> dict:
    out = {}
    for a in assessments or []:
        for f in (a.get("contextualGroundingPolicy") or {}).get("filters", []):
            out[f["type"].lower()] = {"score": round(f.get("score", 0), 3),
                                      "threshold": f.get("threshold"), "action": f.get("action")}
    return out


def check_findings(findings: list[dict], by_id: dict) -> dict:
    cfg = guardrail_config()
    if not cfg:
        return {"enabled": False, "message": "no BEDROCK_GUARDRAIL_ID configured"}
    from agent.nodes import UNCONFIRMED
    enforce = os.getenv("BEDROCK_GUARDRAIL_ENFORCE", "false").lower() == "true"
    client = bedrock_runtime()
    t0 = time.perf_counter()
    flagged, errors = [], []
    for f in findings:
        inv = by_id.get(f["group_id"])
        if not inv:
            continue
        confirmed = f["status"] == "confirmed"
        content = (f["what_moved"] + ("\n" + f["why"] if confirmed else ""))[:MAX_CONTENT]
        label = inv["group"]["primary"]["label"]
        # Unconfirmed findings deliberately state no cause, so only ask what moved;
        # asking "why" would fail RELEVANCE for doing exactly what we want.
        query = (f"What moved in {label} this week, and why?" if confirmed
                 else f"What moved in {label} this week?")[:MAX_QUERY]
        try:
            r = client.apply_guardrail(
                guardrailIdentifier=cfg["id"], guardrailVersion=cfg["version"], source="OUTPUT",
                content=[{"text": {"text": _source_for(inv), "qualifiers": ["grounding_source"]}},
                         {"text": {"text": query, "qualifiers": ["query"]}},
                         {"text": {"text": content, "qualifiers": ["guard_content"]}}])
        except Exception as e:  # a guardrail outage must never kill the report
            f["guardrail"] = {"passed": None, "error": f"{type(e).__name__}: {e}"[:200]}
            errors.append(f["group_id"])
            continue
        scores = _score(r.get("assessments"))
        ok = lambda k: k not in scores or scores[k]["score"] >= (scores[k]["threshold"] or 0)
        # Confirmed: must be grounded AND answer "what moved and why".
        # Unconfirmed: only grounding matters; it states no cause by design, which RELEVANCE penalises.
        passed = ok("grounding") and (ok("relevance") if confirmed else True)
        f["guardrail"] = {"passed": passed, "checked": "what_moved + why" if confirmed else "what_moved (grounding only)",
                          "bedrock_action": r.get("action"), **scores}
        if not passed:
            flagged.append(f["group_id"])
            if enforce and confirmed:
                f["status"] = "unconfirmed"
                f["why"] = f"{UNCONFIRMED} (Bedrock grounding check failed on the original explanation.)"
                f["citations"], f["sources"] = [], []
                f["guardrail"]["enforced"] = True
    ms = round((time.perf_counter() - t0) * 1000)
    checked = sum(1 for f in findings if "guardrail" in f)
    msg = f"Bedrock grounding check: {checked - len(flagged) - len(errors)}/{checked} passed"
    if flagged:
        msg += f", flagged {flagged}" + (" (downgraded)" if enforce else "")
    if errors:
        msg += f", errors on {errors}"
    return {"enabled": True, "guardrail_id": cfg["id"], "version": cfg["version"], "enforce": enforce,
            "checked": checked, "flagged": flagged, "errors": errors, "ms": ms, "message": msg}
