#!/usr/bin/env bash
# Saathi infra setup. Idempotent: safe to re-run.
# Creates: Pub/Sub topics saathi-calls + saathi-audit, BigQuery dataset saathi with tables
# calls + audit, and Pub/Sub -> BigQuery subscriptions that write each JSON message as a row.
# Cost: all within free tiers at prototype volume (Pub/Sub 10 GiB/mo, BigQuery 10 GiB storage
# + 1 TiB query/mo). Budget alerts are configured in the console (not here).
set -euo pipefail

PROJECT="${GOOGLE_CLOUD_PROJECT:-saathi-prototype-516418}"
BQ_LOCATION="${BQ_LOCATION:-asia-south1}"
DATASET="${BQ_DATASET:-saathi}"
HERE="$(cd "$(dirname "$0")" && pwd)"

gcloud config set project "$PROJECT" >/dev/null
PROJECT_NUMBER="$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')"
PUBSUB_SA="service-${PROJECT_NUMBER}@gcp-sa-pubsub.iam.gserviceaccount.com"

echo "== APIs (no-op if already enabled)"
gcloud services enable pubsub.googleapis.com bigquery.googleapis.com firestore.googleapis.com \
  aiplatform.googleapis.com run.googleapis.com secretmanager.googleapis.com \
  cloudbuild.googleapis.com artifactregistry.googleapis.com firebasehosting.googleapis.com \
  discoveryengine.googleapis.com

echo "== BigQuery dataset ${DATASET} (${BQ_LOCATION})"
bq --location="$BQ_LOCATION" show "${PROJECT}:${DATASET}" >/dev/null 2>&1 || \
  bq --location="$BQ_LOCATION" mk --dataset --description "Saathi call log + audit" "${PROJECT}:${DATASET}"

make_table() { # name schema partition_field
  if ! bq show "${PROJECT}:${DATASET}.$1" >/dev/null 2>&1; then
    bq mk --table --time_partitioning_type=DAY --time_partitioning_field="$3" \
      "${PROJECT}:${DATASET}.$1" "$2"
  else
    echo "table $1 exists"
  fi
}
make_table calls "$HERE/schemas/calls.json" date
make_table audit "$HERE/schemas/audit.json" ts

echo "== Pub/Sub service agent may write to BigQuery"
# Ensure the Pub/Sub service agent exists, then grant it BigQuery write access.
gcloud beta services identity create --service=pubsub.googleapis.com --project="$PROJECT" >/dev/null 2>&1 || true
for role in roles/bigquery.dataEditor roles/bigquery.metadataViewer; do
  gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:${PUBSUB_SA}" \
    --role="$role" --condition=None --quiet >/dev/null
done

make_topic_and_sub() { # topic table
  gcloud pubsub topics describe "$1" >/dev/null 2>&1 || gcloud pubsub topics create "$1"
  if ! gcloud pubsub subscriptions describe "$1-to-bq" >/dev/null 2>&1; then
    gcloud pubsub subscriptions create "$1-to-bq" --topic="$1" \
      --bigquery-table="${PROJECT}:${DATASET}.$2" --use-table-schema --drop-unknown-fields
  else
    echo "subscription $1-to-bq exists"
  fi
}
make_topic_and_sub saathi-calls calls
make_topic_and_sub saathi-audit audit

echo "== Done"
gcloud pubsub topics list --format='value(name)'
bq ls "${PROJECT}:${DATASET}"
