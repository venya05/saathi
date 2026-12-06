# infra

| Script | What | Costs money? |
|---|---|---|
| `setup.sh` | Pub/Sub topics `saathi-calls` + `saathi-audit`, BigQuery `saathi.calls` + `saathi.audit`, Pub/Sub→BQ subscriptions (budget alerts are set in the console) | free at our volume |
| `deploy_backend.sh` | Cloud Build image + Cloud Run `saathi-backend` (asia-south1): **min 1** (6–20 Dec; back to 0 after 20 Dec) / max 1, 1 vCPU / 1 GiB, CPU always on while up, session affinity, public; service account `saathi-backend@` | yes (~$0.08/h while an instance is up, $0 idle); asks |
| `deploy_frontend.sh` | `npm run build` with `VITE_API_BASE` = Cloud Run URL, `VITE_USE_MOCKS=0`, then `firebase deploy --only hosting` | free tier; asks |
| `create_memory_engine.py` | One Agent Runtime instance `saathi-memory`, no code: Memory Bank (Flash + text-embedding-005, 30-day TTL) + Sessions. Prints `AGENT_ENGINE_ID` | small (memory generation tokens); asks |
| `../insights_agent/deploy.py` | Insights agent (`--agent sop_manager` for the SOP Manager) to Agent Runtime: min 0 / max 1, 1 vCPU / 1 GiB, as `saathi-agents@` (or `--agent-identity`) | per request only; asks |
| `../insights_agent/register_gemini_enterprise.py` | Adds a deployed agent to the Gemini Enterprise app "Saathi Insights" (`--list` is read-only) | free; asks |
| `schedule_reset.sh` | Cloud Scheduler job `saathi-demo-reset` (asia-south1): `POST /api/demo/reset?force=1` daily at 03:00 IST, 6–20 Dec only (cron `0 3 6-20 12 *`, Asia/Kolkata), with `X-Demo-Code` (from `.env`) + `X-Saathi-Role: manager`. Re-run after the access code changes. Run once now: `gcloud scheduler jobs run saathi-demo-reset --location asia-south1` | free (3 jobs/billing account) |
| `recordings_bucket.sh` | Call recordings bucket `gs://saathi-recordings-<project>` (asia-south1, uniform access, public access prevented, **lifecycle: delete after 30 days**); bucket IAM = only the backend service account (`roles/storage.objectAdmin`, project viewer/editor convenience bindings removed); the SA gets `roles/iam.serviceAccountTokenCreator` on itself to sign the 10-minute recording URLs. Idempotent; `deploy_backend.sh` runs it and sets `RECORDINGS_BUCKET` | < $0.01 (Opus ~25 KB per call minute) |
| `teardown.sh` | 21 Dec (after the 18–19 Dec finale): force-deletes every `saathi*` Agent Runtime instance, the Cloud Scheduler reset job, the Cloud Run service, Artifact Registry repo, staging bucket, **recordings bucket**; disables Hosting | — ; asks |

Order: `setup.sh` (done) → `create_memory_engine.py` → `deploy_backend.sh` (with `AGENT_ENGINE_ID`) → `deploy_frontend.sh`
→ `insights_agent/deploy.py` (+ `--agent sop_manager`) → `register_gemini_enterprise.py`. Python scripts run from
`backend/` with `.venv/bin/python` (needs `google-cloud-aiplatform>=2.2`, now in `backend/requirements.txt`).

## Agent Identity + Agent Gateway (checked 3 Dec, read-only)

- The project now sits under an organization (`331173503647`); CLAUDE.md's "no organization" note is outdated.
- **Agent Identity: available.** `agentidentity.googleapis.com` and `agentidentitycredentials.googleapis.com` can be
  enabled (not yet). Agent Runtime takes `identity_type=AGENT_IDENTITY` when the runtime is created
  (`insights_agent/deploy.py --agent-identity`). Cloud Run's v2 API has `workloadIdentityConfig.identityType =
  IDENTITY_TYPE_AGENT_IDENTITY` (Preview). The installed gcloud (594, GA only) has no flag for it, so it would go
  through `gcloud alpha` or the REST API.
- **Agent Gateway: the API exists** (`networkservices.googleapis.com` v1 `agentGateways`), but it does not fit the
  voice agent's tool calls:
  1. Saathi's tools are in-process Python functions behind `permissions.check()`. A gateway only governs network
     traffic (agent → MCP servers, agents and APIs registered in Agent Registry). Every tool would have to become a
     network service (an MCP server), which adds a hop to each tool call on a sub-second voice turn.
  2. Google-managed gateways govern agents on Agent Runtime or Gemini Enterprise. For Cloud Run (the voice
     gateway) it is a Limited Preview with a sign-up form, and needs a self-managed regional Application Load
     Balancer or Secure Web Proxy.
  3. It needs Agent Registry (`agentregistry.googleapis.com`) and `networkservices` enabled. Pricing is not
     published.
- **Decision:** keep the permission layer + BigQuery audit log (`saathi.audit`, `agent_identity` on every row) as
  the control point for every tool call (CLAUDE.md fallback). Run the two Agent Runtime agents with their own Agent
  Identity, so their BigQuery/Firestore access is granted to the agent principal rather than a shared key.

## Cleanup list: created resources (delete after the finale, 21 Dec; finale is 18–19 Dec; `infra/teardown.sh` covers all of these)

| Created | Resource | How to delete |
|---|---|---|
| 3 Dec | Agent Runtime instance `saathi-memory` (Memory Bank + Sessions), `projects/600330135806/locations/asia-south1/reasoningEngines/2883403273144893440` | `teardown.sh` (force delete, includes memories + sessions) |
| 3 Dec | Cloud Run service `saathi-backend` (asia-south1), https://saathi-backend-600330135806.asia-south1.run.app, min 0 / max 1 | `teardown.sh` |
| 3 Dec | Artifact Registry repo `saathi` (asia-south1) | `teardown.sh` |
| 3 Dec | Secret Manager secret `demo-access-code` | `gcloud secrets delete demo-access-code` |
| 3 Dec | Service accounts `saathi-backend@`, `saathi-build@` (+ project IAM bindings) | `gcloud iam service-accounts delete ...` |
| 3 Dec | Firebase Hosting site https://saathi-prototype-516418.web.app (frontend build 1f1fd6b) | `teardown.sh` (hosting:disable) |
| 3 Dec | Agent Runtime `saathi-insights` (own Agent Identity), `reasoningEngines/2750547084137463808` (asia-south1), min 0 / max 1, 1 vCPU / 1 GiB; principal `agents.global.org-331173503647.system.id.goog/resources/aiplatform/projects/600330135806/locations/asia-south1/reasoningEngines/2750547084137463808` with aiplatform.user, datastore.user, bigquery.dataViewer, bigquery.jobUser, logging.logWriter | `teardown.sh`; then remove the principal's IAM bindings |
| 3 Dec | Gemini Enterprise registration "Saathi Insights agent" in app `saathi-insights_1796162126086` (`.../agents/12900226144948890599`) | `register_gemini_enterprise.py --delete <name>` or console |
| 3 Dec | APIs enabled: agentidentity, agentidentitycredentials; Discovery Engine service agent granted aiplatform.user | leave |
| 3 Dec | Agent Runtime `saathi-sop-manager` (own Agent Identity), `reasoningEngines/3793693347827154944`, min 0 / max 1, 1 vCPU / 1 GiB; principal granted aiplatform.user, datastore.user, logging.logWriter. Registered in Gemini Enterprise (`.../agents/2237688065404462638`). Working (unbound tokens, see below) | `teardown.sh`; remove IAM bindings + registration |
| 6 Dec | Cloud Storage bucket `saathi-recordings-<project>` (asia-south1, 30-day delete rule; call recordings) | `teardown.sh` |
| 6 Dec | Cloud Scheduler job `saathi-demo-reset` (asia-south1), daily 03:00 IST 6–20 Dec; API `cloudscheduler` enabled | `teardown.sh` |
| 3 Dec | Budget "Saathi hackathon (about USD 60)": ₹5,100 (billing account is INR), alerts at 50/80/100% | `gcloud billing budgets delete` (optional) |

**Resolved (3 Dec): Agent Identity + Firestore.** Under Agent Identity, google-auth requests certificate-bound
tokens. BigQuery (REST, mTLS) accepted them, but Firestore's gRPC client doesn't present the certificate, so every
Firestore call returned `401`. Both agents now run with `GOOGLE_API_ENABLE_RUNTIME_BOUND_TOKEN=false` (approved by
the project owner). They keep their own Agent Identity principal and its narrow IAM roles. **Trade-off:** tokens
are no longer tied to the agent's certificate, so a leaked token would work from elsewhere until it expires (~1 h).
Also: Agent Runtime sets `GOOGLE_CLOUD_PROJECT` to the project number, and Firestore then can't find the `(default)`
database, so the deploy passes the id as `SAATHI_PROJECT`. Checked: Insights answers from BigQuery + Firestore; the
SOP Manager lists all 7 SOPs.

## Demo reset (6 Dec)

`POST /api/demo/reset` (docs/API.md §4; access code + `X-Saathi-Role: manager`) puts the demo customers back to the
seed: orders, subscriptions, OTPs, refund idempotency docs, approvals, tickets, follow-ups, seed SOP versions live,
Memory Bank + local memories deleted. Manual run:
`curl -X POST -H "X-Demo-Code: $CODE" -H "X-Saathi-Role: manager" $URL/api/demo/reset`.
Scheduled by `schedule_reset.sh` (03:00 IST, 6–20 Dec); `teardown.sh` deletes the job. The image now includes
`data/seed.json` (backend/Dockerfile) for this.
