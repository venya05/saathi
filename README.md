# Saathi

Real-time voice agent for Indian D2C brands (demo brand: NutriPunch, all data fictional).
Brief: `CLAUDE.md` · API contract: `docs/API.md` · screens: `docs/UI_SPEC.md`.

## Stack as built
- Gemini Live `gemini-3.8-live` (native audio) on **Vertex AI, asia-south1 (Mumbai)**, driven through
  ADK `Runner.run_live`. Mumbai measured ~1.2 s → ~0.9 s with hybrid end-of-speech vs us-central1 ~1.6 s.
- Per-turn English translation + language tag: `gemini-3.5-flash` (Mumbai, falls back to Vertex `global`).
- Firestore (Native, asia-south1) for data; Pub/Sub → BigQuery `saathi.calls` / `saathi.audit`.

## Run locally
```bash
cp .env.example .env                      # Vertex is on by default (GOOGLE_GENAI_USE_VERTEXAI=TRUE)
gcloud auth application-default login     # Vertex, Firestore, Pub/Sub, BigQuery from your laptop

# terminal 1 — backend on :8080
cd backend && python3.11 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m scripts.seed --reset  # load / reset demo data
.venv/bin/uvicorn app.main:app --port 8080

# terminal 2 — frontend on :5173 (proxies /api and /ws to :8080)
cd frontend && npm install && npm run dev
```
Open http://localhost:5173/call (customer) — use Chrome and headphones (stops Saathi hearing herself).

Scripted test call without a browser (16 kHz mono WAV files):
`cd backend && .venv/bin/python -m scripts.test_call a.wav b.wav --barge-in`

Every call logs a `COST $…` line in the backend terminal. Dev cap: `CALL_MAX_SECONDS=120`.
