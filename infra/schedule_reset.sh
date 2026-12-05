#!/usr/bin/env bash
# Cloud Scheduler job saathi-demo-reset: POST /api/demo/reset daily at 03:00 IST, 6–20 Dec only
# (cron "0 3 6-20 12 *", Asia/Kolkata). Free (3 jobs per billing account are free). Deleted by teardown.sh.
# Sends X-Demo-Code (from .env DEPLOY_DEMO_ACCESS_CODE, never printed) + X-Saathi-Role: manager.
# Note: the header is stored in the job's config (readable by project viewers with cloudscheduler access).
set -euo pipefail

PROJECT="${GOOGLE_CLOUD_PROJECT:-saathi-prototype-516418}"
REGION="${RUN_REGION:-asia-south1}"
SERVICE="${SERVICE:-saathi-backend}"
JOB="saathi-demo-reset"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

CODE="$(grep -E '^DEPLOY_DEMO_ACCESS_CODE=' "$ROOT/.env" 2>/dev/null | head -1 | cut -d= -f2- | tr -d '[:space:]"' || true)"
[[ -n "$CODE" ]] || { echo "Set DEPLOY_DEMO_ACCESS_CODE in .env first."; exit 1; }
URL="$(gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION" --format 'value(status.url)')"

gcloud services enable cloudscheduler.googleapis.com --project "$PROJECT"
ARGS=(--project "$PROJECT" --location "$REGION" --schedule "0 3 6-20 12 *" --time-zone "Asia/Kolkata"
      --uri "${URL}/api/demo/reset?force=1" --http-method POST --attempt-deadline 180s
      --description "Saathi demo reset (seed state) 03:00 IST, 6-20 Dec 2026; deleted by infra/teardown.sh")
HDRS="X-Demo-Code=${CODE},X-Saathi-Role=manager,X-Saathi-Name=Scheduler,Content-Type=application/json"
if gcloud scheduler jobs describe "$JOB" --project "$PROJECT" --location "$REGION" >/dev/null 2>&1; then
  gcloud scheduler jobs update http "$JOB" "${ARGS[@]}" --update-headers "$HDRS" >/dev/null
else
  gcloud scheduler jobs create http "$JOB" "${ARGS[@]}" --headers "$HDRS" >/dev/null
fi
unset CODE HDRS
gcloud scheduler jobs describe "$JOB" --project "$PROJECT" --location "$REGION" \
  --format 'table(name.basename(), schedule, timeZone, state, httpTarget.uri)'
echo "Run now: gcloud scheduler jobs run $JOB --location $REGION"
