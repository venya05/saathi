# infra

| Script | What | Costs money? |
|---|---|---|
| `setup.sh` | Pub/Sub topics `saathi-calls` + `saathi-audit`, BigQuery `saathi.calls` + `saathi.audit`, Pub/Sub→BQ subscriptions (budget alerts are set in the console) | free at our volume |
| `deploy_backend.sh` | Build + deploy backend to Cloud Run (min 0, max 2) | yes, asks first |
| `deploy_frontend.sh` | `npm run build` + `firebase deploy --only hosting` | free tier |
| `teardown.sh` | Delete Agent Runtime deployment, Cloud Run service after judging (13 Dec) | — |
