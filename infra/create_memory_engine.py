"""Create ONE Agent Runtime instance for caller memory (Memory Bank) + Agent Runtime Sessions. COSTS MONEY (small).

No agent code is deployed to it, so there is no compute (nothing runs). Charges: Memory Bank memory generation +
embeddings (Gemini Flash / text-embedding tokens after each call, ~$0.01 per call) and memory/session storage
(cents). The voice backend uses it through ADK's VertexAiMemoryBankService / VertexAiSessionService, which take a
reasoningEngines id (that's why it's a Runtime instance and not a standalone memory bank).

    cd backend && .venv/bin/python ../infra/create_memory_engine.py            # asks, then creates
    cd backend && .venv/bin/python ../infra/create_memory_engine.py --dry-run  # prints the config only

Then put the printed id in .env (AGENT_ENGINE_ID=...) and/or redeploy: AGENT_ENGINE_ID=... infra/deploy_backend.sh.
Delete with infra/teardown.sh (force: also deletes the memories and sessions). Needs google-cloud-aiplatform>=2.2.
"""
from __future__ import annotations

import argparse
import json
import os

PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT", "saathi-prototype-516418")
LOCATION = os.getenv("AGENT_ENGINE_LOCATION", "asia-south1")  # Runtime, Sessions and Memory Bank all list asia-south1
DISPLAY_NAME = "saathi-memory"
MODELS = f"projects/{PROJECT}/locations/{LOCATION}/publishers/google/models"

CONFIG = {
    "display_name": DISPLAY_NAME,
    "description": "Saathi caller memory (Memory Bank) + call sessions. Fictional demo data. Delete after 13 Dec 2026.",
    "labels": {"app": "saathi", "teardown": "2026-12-13"},
    "context_spec": {"memory_bank_config": {
        "generation_config": {"model": f"{MODELS}/gemini-3.5-flash"},
        "similarity_search_config": {"embedding_model": f"{MODELS}/text-embedding-005"},
        # every memory expires after 30 days (memory.py also sets ttl per write)
        "ttl_config": {"default_ttl": f"{30 * 86400}s"},
        "disable_memory_revisions": True,  # nothing extra stored
    }},
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    print(f"Create Agent Runtime instance '{DISPLAY_NAME}' in {PROJECT} / {LOCATION} (no code, no compute):")
    print(json.dumps(CONFIG, indent=2))
    if args.dry_run:
        return

    import agentplatform
    client = agentplatform.Client(project=PROJECT, location=LOCATION)
    existing = [r for r in client.runtimes.list() if (r.api_resource.display_name or "") == DISPLAY_NAME]
    if existing:
        print("Already exists:", existing[0].api_resource.name)
        return
    if input("Type 'create' to create it (costs money, small): ").strip() != "create":
        print("Cancelled.")
        return
    runtime = client.runtimes.create(config=CONFIG)  # no agent: Memory Bank + Sessions only
    name = runtime.api_resource.name
    print("Created:", name)
    print(f"\nAGENT_ENGINE_ID={name.rsplit('/', 1)[-1]}\nAGENT_ENGINE_LOCATION={LOCATION}")


if __name__ == "__main__":
    main()
