#!/usr/bin/env bash
# Build the backend image with Cloud Build and deploy it to Cloud Run (asia-south1).
# COSTS MONEY (small): Cloud Build minutes (120 free/day), Artifact Registry storage (~0.5 GB, 0.5 GB free),
# and Cloud Run while an instance is up. Asks before doing anything.
#
#   infra/deploy_backend.sh                      # first deploy or update
#   AGENT_ENGINE_ID=123 infra/deploy_backend.sh  # turn Memory Bank on (id from infra/create_memory_engine.py)
#
# Settings: min instances 1 until 20 Dec (then 0), max 1 (the console feed is per instance; frontend/DEPLOY.md), 1 vCPU / 1 GiB,
# 6-minute call cap, 40 voice calls per day, and a demo access code (DEPLOY_DEMO_ACCESS_CODE in .env -> Secret Manager
# secret demo-access-code; see backend/app/guard.py).
# CPU is always allocated while an instance runs (--no-cpu-throttling) because work continues after a response:
# call-end summaries + memory writes, Test Call Lab runs (started by POST, polled by the page) and SOP tests.
# With min instances 0 (after 20 Dec) the instance shuts down ~15 min after the last request, so idle days cost $0;
# with min 1 (6-20 Dec) one instance stays up: ~$0.08/h, ~$27 for the 14 days.
# Gemini goes through Vertex AI with the service account (no API key; nothing from Secret Manager is needed).
set -euo pipefail

PROJECT="${GOOGLE_CLOUD_PROJECT:-saathi-prototype-516418}"
REGION="${RUN_REGION:-asia-south1}"
SERVICE="${SERVICE:-saathi-backend}"
REPO="${AR_REPO:-saathi}"
SA_NAME="saathi-backend"
SA="${SA_NAME}@${PROJECT}.iam.gserviceaccount.com"
IMAGE="${REGION}-docker.pkg.dev/${PROJECT}/${REPO}/backend:$(git rev-parse --short HEAD 2>/dev/null || date +%s)"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# Memory Bank engine id: shell env, else .env, else whatever the live service already has. A redeploy must never
# silently switch Memory Bank off (set AGENT_ENGINE_ID=off to deploy with local memory on purpose).
if [[ -z "${AGENT_ENGINE_ID:-}" ]]; then
  AGENT_ENGINE_ID="$(grep -E '^AGENT_ENGINE_ID=' "$ROOT/.env" 2>/dev/null | head -1 | cut -d= -f2- | tr -d '[:space:]"' || true)"
fi
if [[ -z "${AGENT_ENGINE_ID:-}" ]]; then
  AGENT_ENGINE_ID="$(gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION" --format=json 2>/dev/null \
    | python3 -c 'import json,sys; e=json.load(sys.stdin)["spec"]["template"]["spec"]["containers"][0].get("env",[]); print(next((x.get("value","") for x in e if x["name"]=="AGENT_ENGINE_ID"),""))' 2>/dev/null || true)"
fi
[[ "${AGENT_ENGINE_ID:-}" == "off" ]] && AGENT_ENGINE_ID=""
# Frontend origins allowed by CORS (Firebase Hosting + local dev).
CORS="${CORS_ORIGINS:-https://${PROJECT}.web.app,https://${PROJECT}.firebaseapp.com,http://localhost:5173,http://localhost:5174}"

cat <<EOF
Deploy ${SERVICE} to Cloud Run
  project ${PROJECT}, region ${REGION}
  image   ${IMAGE}
  service account ${SA}
  min 1 / max 1 instance (back to min 0 after 20 Dec), 1 vCPU, 1 GiB, concurrency 20, timeout 15 min, public URL + demo access code
  6-minute calls, ${VOICE_CALLS_PER_DAY:-40} voice calls per day
  Memory Bank: ${AGENT_ENGINE_ID:-off (local memory fallback)}
  Call recordings: gs://saathi-recordings-${PROJECT} (asia-south1, deleted after 30 days)
Cost: Cloud Run ~\$0.08 per hour while an instance is up (\$0 when idle); build ~3 min of Cloud Build.
EOF
read -r -p "Type 'deploy' to continue: " ok
[[ "$ok" == "deploy" ]] || { echo "Cancelled."; exit 1; }

gcloud config set project "$PROJECT" >/dev/null

echo "== Service account + roles (idempotent)"
gcloud iam service-accounts describe "$SA" >/dev/null 2>&1 || \
  gcloud iam service-accounts create "$SA_NAME" --display-name "Saathi backend (Cloud Run)"
for role in roles/aiplatform.user roles/datastore.user roles/pubsub.publisher \
            roles/bigquery.dataViewer roles/bigquery.jobUser roles/logging.logWriter; do
  gcloud projects add-iam-policy-binding "$PROJECT" --member "serviceAccount:${SA}" --role "$role" \
    --condition=None >/dev/null
done

echo "== Call recordings bucket (infra/recordings_bucket.sh)"
SA="$SA" GOOGLE_CLOUD_PROJECT="$PROJECT" RUN_REGION="$REGION" "$ROOT/infra/recordings_bucket.sh"

echo "== Demo access code -> Secret Manager (value from .env, never printed)"
CODE="$(grep -E '^DEPLOY_DEMO_ACCESS_CODE=' "$ROOT/.env" 2>/dev/null | head -1 | cut -d= -f2- | tr -d '[:space:]"' || true)"
[[ -n "$CODE" ]] || { echo "Set DEPLOY_DEMO_ACCESS_CODE in .env first (local dev stays code-free)."; exit 1; }
gcloud secrets describe demo-access-code >/dev/null 2>&1 || \
  gcloud secrets create demo-access-code --replication-policy automatic --labels app=saathi >/dev/null
CUR="$(gcloud secrets versions access latest --secret demo-access-code 2>/dev/null || true)"
[[ "$CUR" == "$CODE" ]] || printf '%s' "$CODE" | gcloud secrets versions add demo-access-code --data-file=- >/dev/null
unset CUR
gcloud secrets add-iam-policy-binding demo-access-code --member "serviceAccount:${SA}" \
  --role roles/secretmanager.secretAccessor --condition=None >/dev/null

echo "== Artifact Registry repo ${REPO}"
gcloud artifacts repositories describe "$REPO" --location "$REGION" >/dev/null 2>&1 || \
  gcloud artifacts repositories create "$REPO" --repository-format docker --location "$REGION" \
    --description "Saathi images (deleted by infra/teardown.sh)"

echo "== Build service account (Cloud Build's default compute account has no storage access in this org)"
BUILD_SA="saathi-build@${PROJECT}.iam.gserviceaccount.com"
gcloud iam service-accounts describe "$BUILD_SA" >/dev/null 2>&1 || \
  gcloud iam service-accounts create saathi-build --display-name "Saathi image builds (Cloud Build)"
for role in roles/cloudbuild.builds.builder roles/artifactregistry.writer roles/logging.logWriter; do
  gcloud projects add-iam-policy-binding "$PROJECT" --member "serviceAccount:${BUILD_SA}" --role "$role" \
    --condition=None >/dev/null
done

echo "== Build (Cloud Build, Dockerfile at backend/Dockerfile, context = repo root)"
cd "$ROOT"
CB="$(mktemp -t saathi-cloudbuild.XXXXXX).yaml"
cat > "$CB" <<EOF
steps:
- name: gcr.io/cloud-builders/docker
  args: ["build", "-f", "backend/Dockerfile", "-t", "${IMAGE}", "."]
images: ["${IMAGE}"]
serviceAccount: projects/${PROJECT}/serviceAccounts/${BUILD_SA}
options:
  logging: CLOUD_LOGGING_ONLY
EOF
gcloud builds submit . --region "$REGION" --config "$CB"
rm -f "$CB"

echo "== Deploy"
ENV="GOOGLE_GENAI_USE_VERTEXAI=TRUE,GOOGLE_CLOUD_PROJECT=${PROJECT},GOOGLE_CLOUD_LOCATION=asia-south1"
ENV+=",RUN_REGION=${REGION},CALL_MAX_SECONDS=360,VOICE_CALLS_PER_DAY=${VOICE_CALLS_PER_DAY:-40}"
ENV+=",AGENT_ENGINE_ID=${AGENT_ENGINE_ID:-}"
ENV+=",AGENT_ENGINE_LOCATION=${AGENT_ENGINE_LOCATION:-asia-south1}"
ENV+=",RECORDINGS_BUCKET=saathi-recordings-${PROJECT}"  # BACKEND_SA: config.py default (an "@" would break the ^@^ delimiter)
# min-instances 1 while judging runs (no cold start for judges, ~$0.08/h always on). Back to 0 after 20 Dec.
gcloud run deploy "$SERVICE" --image "$IMAGE" --region "$REGION" --service-account "$SA" \
  --min-instances 1 --max-instances 1 --cpu 1 --memory 1Gi --concurrency 20 --timeout 900 \
  --no-cpu-throttling --session-affinity --allow-unauthenticated \
  --set-env-vars "^@^${ENV//,/@}@CORS_ORIGINS=${CORS}" \
  --set-secrets DEMO_ACCESS_CODE=demo-access-code:latest

URL="$(gcloud run services describe "$SERVICE" --region "$REGION" --format 'value(status.url)')"
echo "== Smoke test ${URL}/api/health  (/healthz is reserved by Cloud Run)"
curl -fsS "${URL}/api/health" && echo
echo "Backend URL: ${URL}   (infra/deploy_frontend.sh reads it from Cloud Run)"
