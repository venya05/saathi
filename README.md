# Saathi

Real-time voice agent for Indian D2C brands (demo brand: DesiFuel, all data fictional).
Brief: `CLAUDE.md` · API contract: `docs/API.md` · screens: `docs/UI_SPEC.md`.

## Run locally
```bash
cp .env.example .env            # then paste your Gemini API key into GOOGLE_API_KEY
gcloud auth application-default login   # Firestore / Pub/Sub / BigQuery from your laptop

cd backend && python3.11 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --reload --port 8080

cd frontend && npm install && npm run dev   # http://localhost:5173/call  (customer)  /console (supervisor)
```
