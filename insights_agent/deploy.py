"""Deploy the Insights agent (or the SOP Manager) to Agent Runtime. COSTS MONEY (small); asks before deploying.

    cd backend && .venv/bin/python ../insights_agent/deploy.py                    # Insights agent
    cd backend && .venv/bin/python ../insights_agent/deploy.py --agent sop_manager
    cd backend && .venv/bin/python ../insights_agent/deploy.py --dry-run          # stage + print, no deploy
    ... --engine-id 123   update an existing deployment in place (same id, so Gemini Enterprise keeps working)

Cheapest setup: min_instances=0 (the docs default is 1, so it is set explicitly), max_instances=1, the smallest
size (1 vCPU / 1 GiB). Billed only while a request runs ($0.085/vCPU-h + $0.009/GiB-h); a cold start after idle
takes ~10-30 s. Runs as the service account saathi-agents@ (BigQuery read + jobs, Firestore, Vertex AI); with
--agent-identity it runs as its own Agent Identity principal instead (see infra/README.md).

Uses ADK's own `adk deploy agent_engine` code path (google.adk.cli.cli_deploy.to_agent_engine): it builds a
container from the agent folder, the backend's `app` package (Firestore, SOPs, Flash helpers) and, for the SOP
Manager, `testlab` (draft tests). Needs google-cloud-aiplatform[agent_engines,adk]>=2.2 in the backend venv.
Then register it in the Gemini Enterprise app with register_gemini_enterprise.py. Delete with infra/teardown.sh.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT", "saathi-prototype-516418")
LOCATION = os.getenv("AGENT_ENGINE_LOCATION", "asia-south1")
SA = f"saathi-agents@{PROJECT}.iam.gserviceaccount.com"

AGENTS = {
    "insights": {
        "folder": ROOT / "insights_agent" / "insights_agent",
        "display_name": "saathi-insights",
        "description": "Saathi Insights: answers managers' questions over the call log (BigQuery) and drafts SOPs "
                       "from calls a teammate resolved. Fictional NutriPunch demo data.",
        "extra": [ROOT / "backend" / "app"],
        "requirements": ["google-adk==2.15.1", "google-genai==2.34.0", "google-cloud-firestore==2.34.1",
                         "google-cloud-bigquery==3.47.0", "pydantic>=2"],
    },
    "sop_manager": {
        "folder": ROOT / "sop_manager",
        "display_name": "saathi-sop-manager",
        "description": "Saathi SOP Manager: change how Saathi handles calls by talking to it; drafts SOP versions, "
                       "tests them and publishes with rollback. Fictional NutriPunch demo data.",
        "extra": [ROOT / "backend" / "app", ROOT / "testlab"],
        "requirements": [ln.split("#", 1)[0].strip() for ln in (ROOT / "backend" / "requirements.txt").read_text().splitlines()
                         if ln.split("#", 1)[0].strip()],
    },
}

RUNTIME_CONFIG = {
    "min_instances": 0,
    "max_instances": 1,
    "resource_limits": {"cpu": "1", "memory": "1Gi"},
    "container_concurrency": 3,  # docs: 2 x cpu + 1
    "labels": {"app": "saathi", "teardown": "2026-12-21"},
}

ENV = {  # not secrets; Gemini goes through Vertex AI with the runtime identity (no API key)
    "GOOGLE_GENAI_USE_VERTEXAI": "TRUE",
    "SAATHI_PROJECT": PROJECT,  # Agent Runtime's GOOGLE_CLOUD_PROJECT is the project number (Firestore needs the id)
    "FLASH_MODEL": "gemini-3.5-flash",
    "BQ_DATASET": "saathi",
    "BQ_TABLE": "calls",
    # Approved 3 Dec: Agent Identity tokens are certificate-bound by default; BigQuery (REST) presents the certificate
    # over mTLS but the Firestore gRPC client doesn't, so Firestore answered 401. Unbound tokens are still issued to
    # the agent's own identity; trade-off: a leaked token works without the certificate (until it expires, ~1 h).
    "GOOGLE_API_ENABLE_RUNTIME_BOUND_TOKEN": "false",
}


SA_ROLES = ["roles/aiplatform.user", "roles/datastore.user", "roles/bigquery.dataViewer", "roles/bigquery.jobUser",
            "roles/logging.logWriter"]


def ensure_service_account() -> None:
    """saathi-agents@ with only what the agents use (idempotent)."""
    import subprocess
    run = lambda *c: subprocess.run(["gcloud", *c, "--project", PROJECT], check=False, capture_output=True, text=True)
    if run("iam", "service-accounts", "describe", SA).returncode != 0:
        subprocess.run(["gcloud", "iam", "service-accounts", "create", SA.split("@")[0], "--project", PROJECT,
                        "--display-name", "Saathi agents (Agent Runtime)"], check=True)
    for role in SA_ROLES:
        r = run("projects", "add-iam-policy-binding", PROJECT, "--member", f"serviceAccount:{SA}", "--role", role,
                "--condition=None")
        print(f"  {role}: {'ok' if r.returncode == 0 else r.stderr.strip()[:120]}")


def stage(name: str, tmp: Path) -> tuple[Path, Path, Path]:
    a = AGENTS[name]
    folder = tmp / name
    shutil.copytree(a["folder"], folder, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".env*"))
    (folder / "requirements.txt").write_text("\n".join(r for r in a["requirements"] if not r.startswith("#")) + "\n")
    cfg = tmp / "agent_engine_config.json"
    cfg.write_text(json.dumps(RUNTIME_CONFIG, indent=2))
    env = tmp / "deploy.env"
    env.write_text("".join(f"{k}={v}\n" for k, v in ENV.items()))
    return folder, cfg, env


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--agent", choices=sorted(AGENTS), default="insights")
    ap.add_argument("--engine-id", help="update this existing deployment instead of creating one")
    ap.add_argument("--agent-identity", action="store_true", help="run as its own Agent Identity, not saathi-agents@")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    a = AGENTS[args.agent]

    with tempfile.TemporaryDirectory(prefix="saathi-deploy-") as t:
        folder, cfg, env = stage(args.agent, Path(t))
        print(f"Deploy {a['display_name']} to Agent Runtime ({PROJECT} / {LOCATION})"
              f"{' -> update ' + args.engine_id if args.engine_id else ' (new)'}")
        print("  runtime:", json.dumps(RUNTIME_CONFIG))
        print("  identity:", "Agent Identity" if args.agent_identity else SA)
        print("  code:", folder.name, "+", ", ".join(p.name for p in a["extra"]))
        print("  requirements:", (folder / "requirements.txt").read_text().split())
        print("  env:", ENV)
        if args.dry_run:
            return
        if input("Type 'deploy' to deploy (costs money, small): ").strip() != "deploy":
            print("Cancelled.")
            return
        if not args.agent_identity:
            ensure_service_account()
        engine_id = args.engine_id
        if args.agent_identity and not engine_id:
            # identity_type is a create-time field (ADK's update call can't set it): create the empty runtime with
            # its own Agent Identity first, then deploy the code into it.
            import agentplatform
            c = agentplatform.Client(project=PROJECT, location=LOCATION)
            r = c.runtimes.create(config={"display_name": a["display_name"], "identity_type": "AGENT_IDENTITY",
                                          "labels": RUNTIME_CONFIG["labels"]})
            engine_id = r.api_resource.name.rsplit("/", 1)[-1]
            print("  created runtime with Agent Identity:", r.api_resource.name,
                  "\n  principal:", getattr(r.api_resource.spec, "effective_identity", None) if r.api_resource.spec else None)
        from google.adk.cli.cli_deploy import to_agent_engine
        to_agent_engine(
            agent_folder=str(folder),
            temp_folder=str(Path(t) / "build"),
            agent_engine_id=engine_id,
            project=PROJECT,
            region=LOCATION,
            display_name=a["display_name"],
            description=a["description"],
            env_file=str(env),
            agent_engine_config_file=str(cfg),
            extra_packages=[str(p) for p in a["extra"]],
            service_account=None if args.agent_identity else SA,
            skip_agent_import_validation=False,  # fail the build early if the agent can't import
        )
    print("Next: register it in the Gemini Enterprise app with insights_agent/register_gemini_enterprise.py")


if __name__ == "__main__":
    main()
