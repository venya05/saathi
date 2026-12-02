#!/usr/bin/env bash
# Build the frontend against the deployed backend and publish it to Firebase Hosting.
# Free tier (10 GB storage, 360 MB/day transfer). Asks before deploying.
#
#   infra/deploy_frontend.sh            # backend URL read from Cloud Run (run deploy_backend.sh first)
#   API_BASE=https://... infra/deploy_frontend.sh
#
# The page talks to Cloud Run directly (VITE_API_BASE), because Firebase Hosting rewrites can't carry WebSockets.
# The backend's CORS_ORIGINS already lists https://<project>.web.app and .firebaseapp.com.
# Builds with VITE_USE_MOCKS=0, so every page shows live data only.
set -euo pipefail

PROJECT="${GOOGLE_CLOUD_PROJECT:-saathi-prototype-516418}"
REGION="${RUN_REGION:-asia-south1}"
SERVICE="${SERVICE:-saathi-backend}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

API_BASE="${API_BASE:-$(gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION" \
  --format 'value(status.url)' 2>/dev/null || true)}"
[[ -n "$API_BASE" ]] || { echo "No backend URL. Run infra/deploy_backend.sh first or set API_BASE."; exit 1; }

echo "Frontend -> Firebase Hosting (${PROJECT}), backend ${API_BASE}, mocks off"
read -r -p "Type 'deploy' to continue: " ok
[[ "$ok" == "deploy" ]] || { echo "Cancelled."; exit 1; }

cd "$ROOT/frontend"
[[ -d node_modules ]] || npm ci
VITE_API_BASE="$API_BASE" VITE_USE_MOCKS=0 npm run build
cd "$ROOT"   # firebase.json (public: frontend/dist) lives at the repo root
firebase deploy --only hosting --project "$PROJECT"
echo "Live at https://${PROJECT}.web.app"
