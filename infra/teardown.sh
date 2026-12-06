#!/usr/bin/env bash
# After the finale (18–19 Dec) — run on 21 Dec (CLAUDE.md §6): delete everything that can cost money. Lists first, then asks.
#   - Agent Runtime instances named saathi-* (Insights agent, SOP Manager, Memory Bank + Sessions), with their
#     memories and sessions (force delete)
#   - Cloud Run service saathi-backend, its images in Artifact Registry, and the deploy staging bucket
#   - Call recordings bucket saathi-recordings-<project> (all recordings)
#   - Cloud Scheduler job saathi-demo-reset (daily demo reset)
#   - Firebase Hosting site (disabled; the project's free tier is kept)
# Keeps: Firestore data, BigQuery dataset, Pub/Sub (free at this volume; delete the project to remove all).
# Remove the Gemini Enterprise app registrations in the console (Gemini Enterprise > Agents) before or after.
set -euo pipefail

PROJECT="${GOOGLE_CLOUD_PROJECT:-saathi-prototype-516418}"
REGION="${RUN_REGION:-asia-south1}"
AR_LOCATION="${AGENT_ENGINE_LOCATION:-asia-south1}"
SERVICE="${SERVICE:-saathi-backend}"
REPO="${AR_REPO:-saathi}"
BUCKET="gs://${PROJECT}-agent-staging"
REC_BUCKET="gs://saathi-recordings-${PROJECT}"
API="https://${AR_LOCATION}-aiplatform.googleapis.com/v1/projects/${PROJECT}/locations/${AR_LOCATION}/reasoningEngines"
TOKEN="$(gcloud auth print-access-token)"

ENGINES="$(curl -fsS -H "Authorization: Bearer ${TOKEN}" "$API" | python3 -c '
import json, sys
for e in json.load(sys.stdin).get("reasoningEngines", []):
    if e.get("displayName", "").startswith("saathi"):
        print(e["name"], e["displayName"])')"

echo "Will delete in ${PROJECT}:"
echo "  Agent Runtime instances:"; echo "${ENGINES:-    (none)}" | sed 's/^/    /'
gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION" >/dev/null 2>&1 \
  && echo "  Cloud Run service ${SERVICE} (${REGION})"
gcloud artifacts repositories describe "$REPO" --project "$PROJECT" --location "$REGION" >/dev/null 2>&1 \
  && echo "  Artifact Registry repo ${REPO} (${REGION})"
gcloud storage buckets describe "$BUCKET" --project "$PROJECT" >/dev/null 2>&1 && echo "  Bucket ${BUCKET}"
gcloud storage buckets describe "$REC_BUCKET" --project "$PROJECT" >/dev/null 2>&1 && echo "  Bucket ${REC_BUCKET} (call recordings)"
gcloud scheduler jobs describe saathi-demo-reset --project "$PROJECT" --location "$REGION" >/dev/null 2>&1 \
  && echo "  Cloud Scheduler job saathi-demo-reset (${REGION})"
echo "  Firebase Hosting site ${PROJECT} (disable)"
read -r -p "Type 'delete' to delete all of the above: " ok
[[ "$ok" == "delete" ]] || { echo "Cancelled."; exit 1; }

while read -r name _; do
  [[ -n "$name" ]] || continue
  echo "== delete ${name}"
  curl -fsS -X DELETE -H "Authorization: Bearer ${TOKEN}" \
    "https://${AR_LOCATION}-aiplatform.googleapis.com/v1/${name}?force=true" >/dev/null && echo "   requested"
done <<< "$ENGINES"

gcloud scheduler jobs delete saathi-demo-reset --project "$PROJECT" --location "$REGION" --quiet 2>/dev/null || true
gcloud run services delete "$SERVICE" --project "$PROJECT" --region "$REGION" --quiet 2>/dev/null || true
gcloud artifacts repositories delete "$REPO" --project "$PROJECT" --location "$REGION" --quiet 2>/dev/null || true
gcloud storage rm -r "$BUCKET" --project "$PROJECT" 2>/dev/null || true
gcloud storage rm -r "$REC_BUCKET" --project "$PROJECT" 2>/dev/null || true
firebase hosting:disable --project "$PROJECT" --force 2>/dev/null || true

echo "== Left over (should be empty):"
curl -fsS -H "Authorization: Bearer ${TOKEN}" "$API"; echo
gcloud run services list --project "$PROJECT" --format 'value(metadata.name)'
echo "Also: remove the agents from the Gemini Enterprise app, and end its trial if not needed."
