# Paste this into Claude Code as your first message

I'm building Saathi, a real-time voice agent for Indian D2C brands, for the "Build with Google Gemini" hackathon (PS 03). Read CLAUDE.md first, then docs/UI_SPEC.md, docs/DEMO_SCRIPT.md and data/seed.json. The UI must match the approved mockups in design/mockups/*.dc.html (they use a small templating runtime and won't open on their own; read them as HTML/CSS reference and port each to a React + TypeScript page).

Work in this order and stop after each step so I can test:
1. Scaffold the repo exactly as in CLAUDE.md section 3 (backend FastAPI, frontend React + Vite + TS, infra scripts). Add a .env.example; never commit secrets.
2. Write infra/setup.sh with the gcloud commands for: enabling APIs (Gemini/Agent Platform, Firestore, Pub/Sub, BigQuery, Cloud Run, Secret Manager), Firestore Native, a Pub/Sub topic + BigQuery table for calls, and budget alerts at $25/$50/$75/$90. Don't run anything that costs money without asking me.
3. scripts/seed.py to load data/seed.json into Firestore (with --reset).
4. The Gemini Live voice loop: browser mic page (Customer screen) → WebSocket → backend → Gemini Live native audio, with barge-in, per-turn latency and English translation of each turn. Check the current Live model id and ADK APIs in the official docs before coding; tell me what you found.
5. Then continue with the build order in CLAUDE.md section 5.

Rules: every tool goes through permissions.check(); keep all data fictional; keep Gemini usage on the free-tier key while developing; ask before deploying to Cloud Run or Agent Runtime.
