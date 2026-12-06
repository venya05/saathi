#!/usr/bin/env bash
# Call recordings bucket (idempotent; deploy_backend.sh runs it before each deploy):
#   gs://saathi-recordings-<project>, asia-south1, uniform bucket-level access, public access prevented,
#   lifecycle: every object deleted 30 days after upload. Bucket IAM: only the backend service account
#   (roles/storage.objectAdmin); the project-viewer/editor convenience bindings are removed (project owners keep
#   access through their project role). The service account may sign its own blobs (signed URLs via IAM signBlob).
# Cost: Opus ~25 KB per minute of call; a few MB in total at demo volume (free tier: 5 GB in US regions; in
# asia-south1 ~$0.023/GB/month, i.e. < $0.01).
set -euo pipefail
PROJECT="${GOOGLE_CLOUD_PROJECT:-saathi-prototype-516418}"
REGION="${RUN_REGION:-asia-south1}"
SA="${SA:-saathi-backend@${PROJECT}.iam.gserviceaccount.com}"
BUCKET="gs://saathi-recordings-${PROJECT}"

if ! gcloud storage buckets describe "$BUCKET" --project "$PROJECT" >/dev/null 2>&1; then
  echo "== create ${BUCKET} (${REGION})"
  gcloud storage buckets create "$BUCKET" --project "$PROJECT" --location "$REGION" \
    --uniform-bucket-level-access --public-access-prevention --default-storage-class STANDARD
fi
LC="$(mktemp -t saathi-lifecycle.XXXXXX).json"
echo '{"rule": [{"action": {"type": "Delete"}, "condition": {"age": 30}}]}' > "$LC"
gcloud storage buckets update "$BUCKET" --lifecycle-file "$LC" --update-labels app=saathi >/dev/null
rm -f "$LC"

gcloud storage buckets add-iam-policy-binding "$BUCKET" --member "serviceAccount:${SA}" \
  --role roles/storage.objectAdmin >/dev/null
for b in "projectViewer:${PROJECT} roles/storage.legacyBucketReader" "projectViewer:${PROJECT} roles/storage.legacyObjectReader" \
         "projectEditor:${PROJECT} roles/storage.legacyBucketOwner" "projectEditor:${PROJECT} roles/storage.legacyObjectOwner"; do
  read -r member role <<< "$b"
  gcloud storage buckets remove-iam-policy-binding "$BUCKET" --member "$member" --role "$role" >/dev/null 2>&1 || true
done
gcloud iam service-accounts add-iam-policy-binding "$SA" --project "$PROJECT" --member "serviceAccount:${SA}" \
  --role roles/iam.serviceAccountTokenCreator --condition=None >/dev/null
echo "Recordings bucket ${BUCKET}: 30-day delete rule, only ${SA} has object access."
