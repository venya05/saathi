"""Register a deployed Agent Runtime agent in the Gemini Enterprise app "Saathi Insights" (as the admin; test in Preview).

    cd backend && .venv/bin/python ../insights_agent/register_gemini_enterprise.py --list            # apps + agents (read-only)
    cd backend && .venv/bin/python ../insights_agent/register_gemini_enterprise.py --engine-id 123   # Insights agent
    cd backend && .venv/bin/python ../insights_agent/register_gemini_enterprise.py --agent sop_manager --engine-id 456

Free by itself (it is a registration; the agent's runtime bills per request). Uses the Discovery Engine API
(v1alpha .../assistants/default_assistant/agents with adkAgentDefinition.provisionedReasoningEngine), per
https://docs.cloud.google.com/gemini/enterprise/docs/register-and-manage-an-adk-agent. Needs the Gemini Enterprise
Admin role. The app finds the agent by its reasoningEngines name, so redeploying with --engine-id keeps it working.
Remove with --delete <agent resource name> (or in the console: Gemini Enterprise > Agents).
"""
from __future__ import annotations

import argparse
import json
import os
import urllib.error
import urllib.request

import google.auth
import google.auth.transport.requests

PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT", "saathi-prototype-516418")
AR_LOCATION = os.getenv("AGENT_ENGINE_LOCATION", "asia-south1")
GE_LOCATION = os.getenv("GEMINI_ENTERPRISE_LOCATION", "global")  # app location: global | us | eu
APP_NAME = os.getenv("GEMINI_ENTERPRISE_APP", "Saathi Insights")

AGENTS = {
    "insights": ("Saathi Insights agent",
                 "Ask about Saathi's calls: resolution, handoffs and why they rose, languages, retention, revenue saved, "
                 "latency, cost. Drafts an SOP from calls a teammate resolved (drafts are tested and published on the "
                 "SOPs page). Fictional NutriPunch demo data."),
    "sop_manager": ("Saathi SOP Manager",
                    "Change how Saathi handles calls by telling it, in any language. It drafts a new SOP version, shows "
                    "the diff and conflicts with Settings, runs test calls on the draft and publishes with rollback. "
                    "Fictional NutriPunch demo data."),
}


def _host() -> str:
    return "discoveryengine.googleapis.com" if GE_LOCATION == "global" else f"{GE_LOCATION}-discoveryengine.googleapis.com"


def call(method: str, path: str, body: dict | None = None) -> dict:
    creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    creds.refresh(google.auth.transport.requests.Request())
    req = urllib.request.Request(f"https://{_host()}/v1alpha/{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {creds.token}", "X-Goog-User-Project": PROJECT,
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raise SystemExit(f"{method} {path} -> {e.code}: {e.read().decode()[:600]}")


def collection() -> str:
    return f"projects/{PROJECT}/locations/{GE_LOCATION}/collections/default_collection"


def find_app(app_id: str | None) -> str:
    if app_id:
        return app_id
    engines = call("GET", f"{collection()}/engines").get("engines", [])
    hit = [e for e in engines if e.get("displayName") == APP_NAME]
    if not hit:
        raise SystemExit(f"No Gemini Enterprise app named '{APP_NAME}'. Apps: {[e.get('displayName') for e in engines]}")
    return hit[0]["name"].rsplit("/", 1)[-1]


def agents_path(app_id: str) -> str:
    return f"{collection()}/engines/{app_id}/assistants/default_assistant/agents"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--agent", choices=sorted(AGENTS), default="insights")
    ap.add_argument("--engine-id", help="reasoningEngines id printed by deploy.py")
    ap.add_argument("--app-id", help="Gemini Enterprise app (engine) id; default: find the app by name")
    ap.add_argument("--list", action="store_true", help="list the app's agents (read-only)")
    ap.add_argument("--delete", metavar="AGENT_NAME", help="remove a registration (full agent resource name)")
    args = ap.parse_args()

    if args.delete:
        call("DELETE", args.delete)
        print("Removed", args.delete)
        return
    app_id = find_app(args.app_id)
    if args.list:
        for a in call("GET", agents_path(app_id)).get("agents", []):
            eng = a.get("adkAgentDefinition", {}).get("provisionedReasoningEngine", {}).get("reasoningEngine")
            print(a["name"], "|", a.get("displayName"), "|", eng)
        return
    if not args.engine_id:
        raise SystemExit("--engine-id is required (from deploy.py)")
    name, desc = AGENTS[args.agent]
    engine = f"projects/{PROJECT}/locations/{AR_LOCATION}/reasoningEngines/{args.engine_id}"
    existing = [a for a in call("GET", agents_path(app_id)).get("agents", [])
                if a.get("adkAgentDefinition", {}).get("provisionedReasoningEngine", {}).get("reasoningEngine") == engine]
    if existing:
        print("Already registered:", existing[0]["name"])
        return
    body = {"displayName": name, "description": desc,
            "adkAgentDefinition": {"provisionedReasoningEngine": {"reasoningEngine": engine}}}
    print(f"Register in app {app_id} ({GE_LOCATION}):\n{json.dumps(body, indent=2)}")
    if input("Type 'register' to continue: ").strip() != "register":
        print("Cancelled.")
        return
    r = call("POST", agents_path(app_id), body)
    print("Registered:", r.get("name"), "\nOpen the app > Agents > Preview to try it.")


if __name__ == "__main__":
    main()
