"""One-time AWS Bedrock setup and checks.

    python -m infra.bedrock_setup check        # credentials, region, model access
    python -m infra.bedrock_setup guardrail    # create (or reuse) the grounding guardrail and its latest version
    python -m infra.bedrock_setup guardrail --new-version   # publish a new version after editing the policy

The guardrail only has a contextual grounding policy: it scores whether a
finding is supported by its source (GROUNDING) and answers the question
(RELEVANCE). Prints the .env lines to paste.
"""
import sys

import boto3

import config  # noqa: F401  (loads .env)
from providers import AWS_REGION, profile

NAME = "ravenstack-report-grounding"
GROUNDING_THRESHOLD = 0.6   # 0-1; higher = stricter. Paraphrased numbers score lower, so not too strict.
RELEVANCE_THRESHOLD = 0.5


def check() -> None:
    ident = boto3.client("sts", region_name=AWS_REGION).get_caller_identity()
    print(f"AWS identity : {ident['Arn']}")
    print(f"Region       : {AWS_REGION}")
    p = profile("bedrock")
    print(f"Chat model   : {p.chat_model or '(BEDROCK_CHAT_MODEL_ID not set)'}")
    print(f"Embeddings   : {p.embedding_model} ({p.embed_dim}-d)")
    from providers import health
    for c in health("bedrock")["checks"]:
        print(f"  [{'ok' if c['ok'] else 'FAIL'}] {c['check']}: {c.get('detail')}")


def guardrail() -> None:
    bedrock = boto3.client("bedrock", region_name=AWS_REGION)
    existing = next((g for g in bedrock.list_guardrails()["guardrails"] if g["name"] == NAME), None)
    if existing:
        gid = existing["id"]
        print(f"Reusing guardrail {NAME} ({gid})")
    else:
        g = bedrock.create_guardrail(
            name=NAME,
            description="Checks that RavenStack anomaly findings are grounded in their source data and documents.",
            contextualGroundingPolicyConfig={"filtersConfig": [
                {"type": "GROUNDING", "threshold": GROUNDING_THRESHOLD},
                {"type": "RELEVANCE", "threshold": RELEVANCE_THRESHOLD}]},
            blockedInputMessaging="Blocked by the RavenStack guardrail.",
            blockedOutputsMessaging="Blocked by the RavenStack guardrail: not grounded in the sources.",
        )
        gid = g["guardrailId"]
        print(f"Created guardrail {NAME} ({gid})")
    if existing and "--new-version" not in sys.argv:
        versions = [g["version"] for g in bedrock.list_guardrails(guardrailIdentifier=gid)["guardrails"]
                    if g["version"] != "DRAFT"]
        version = max(versions, key=int) if versions else None
    else:
        version = None
    if version is None:  # first run, or --new-version after changing the policy
        version = bedrock.create_guardrail_version(guardrailIdentifier=gid, description="report grounding")["version"]
    print("\nAdd to .env:")
    print(f"BEDROCK_GUARDRAIL_ID={gid}")
    print(f"BEDROCK_GUARDRAIL_VERSION={version}")


if __name__ == "__main__":
    {"check": check, "guardrail": guardrail}[sys.argv[1] if len(sys.argv) > 1 else "check"]()
