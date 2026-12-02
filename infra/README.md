# infra

| Script | What | Costs money? |
|---|---|---|
| `setup.sh` | Pub/Sub topics `saathi-calls` + `saathi-audit`, BigQuery `saathi.calls` + `saathi.audit`, Pub/Sub→BQ subscriptions (budget alerts are set in the console) | free at our volume |
| `deploy_backend.sh` | Cloud Build image + Cloud Run `saathi-backend` (asia-south1): min 0 / max 2, 1 vCPU / 1 GiB, CPU always on while up, session affinity, public; service account `saathi-backend@` | yes (~$0.08/h while an instance is up, $0 idle); asks |
| `deploy_frontend.sh` | `npm run build` with `VITE_API_BASE` = Cloud Run URL, `VITE_USE_MOCKS=0`, then `firebase deploy --only hosting` | free tier; asks |
| `create_memory_engine.py` | One Agent Runtime instance `saathi-memory`, no code: Memory Bank (Flash + text-embedding-005, 30-day TTL) + Sessions. Prints `AGENT_ENGINE_ID` | small (memory generation tokens); asks |
| `../insights_agent/deploy.py` | Insights agent (`--agent sop_manager` for the SOP Manager) to Agent Runtime: min 0 / max 1, 1 vCPU / 1 GiB, as `saathi-agents@` (or `--agent-identity`) | per request only; asks |
| `../insights_agent/register_gemini_enterprise.py` | Adds a deployed agent to the Gemini Enterprise app "Saathi Insights" (`--list` is read-only) | free; asks |
| `teardown.sh` | 13 Dec: force-deletes every `saathi*` Agent Runtime instance, the Cloud Run service, Artifact Registry repo, staging bucket; disables Hosting | — ; asks |

Order: `setup.sh` (done) → `create_memory_engine.py` → `deploy_backend.sh` (with `AGENT_ENGINE_ID`) → `deploy_frontend.sh`
→ `insights_agent/deploy.py` (+ `--agent sop_manager`) → `register_gemini_enterprise.py`. Python scripts run from
`backend/` with `.venv/bin/python` (needs `google-cloud-aiplatform>=2.2`, now in `backend/requirements.txt`).
