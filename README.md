# Saathi

**Multilingual voice AI for customer support, built on Gemini Live and Gemini Enterprise.**

## Screenshots

**Live call console:** every turn with an English translation, latency, tool calls and the masked OTP.
![Live call console](docs/screenshots/01-live-call-console.jpg)

**SOP-driven retention:** Saathi asks why the caller is cancelling and offers a pause, following the brand's subscriptions SOP.
![SOP-driven retention](docs/screenshots/02-sop-driven-retention.jpg)

**Copilot takeover:** a teammate takes the call with a summary and a suggested reply, then hands it back to Saathi.
![Copilot takeover](docs/screenshots/03-copilot-takeover.jpg)

**Action settings:** each action is Auto, Approval, Copilot or Off, with safety limits enforced in code.
![Action settings](docs/screenshots/04-action-settings.jpg)

**Train Saathi / SOP Manager:** a spoken or typed request becomes a versioned SOP draft, tested before it is published.
![Train Saathi / SOP Manager](docs/screenshots/05-train-saathi-sop-manager.jpg)

**Test Call Lab:** AI customers call Saathi in a sandbox before any change goes live.
![Test Call Lab](docs/screenshots/06-test-call-lab.jpg)

**Dashboard ROI:** resolution rate, latency, revenue saved and cost per resolved call compared with a person.
![Dashboard ROI](docs/screenshots/07-dashboard-roi.jpg)

**Insights agent:** managers ask about calls, cancellations and languages from the Gemini Enterprise app.
![Insights agent](docs/screenshots/08-insights-agent.jpg)

> Screenshots from the live prototype; NutriPunch is a fictional demo brand.

Saathi answers a brand's customer calls in the caller's own language (Hinglish, Hindi, Tamil-English, English and
more), takes real actions in the brand's systems, and hands hard calls to a person, then takes them back.

- **The brand controls behaviour with SOPs.** What Saathi asks, explains and offers comes from the brand's standard
  operating procedures. Support agents can change an SOP by just talking to Saathi ("Train Saathi"). Each change
  becomes a draft, is tested in the Test Call Lab, published with version history, and can be rolled back.
- **The brand controls permissions with action settings.** Every action (refund, address change, cancellation,
  replacement…) is **Auto**, **Approval**, **Copilot** (a teammate takes it) or **Off**. The check lives in code,
  so no prompt can get around it. OTP verification guards risky actions.
- **Humans stay in control.** Supervisors see every live call with an English translation, and can **listen**,
  **whisper** to Saathi, **take over**, approve actions, and **hand the call back**.
- **Managers get answers.** An Insights agent in the Gemini Enterprise app answers questions like "why did handoffs
  rise?" from the call log and drafts SOP fixes.

## Live demo

**https://saathi-prototype-516418.web.app/console**. The demo is protected; the **access code is available on
request**.

> NutriPunch is a fictional demo brand. All customers, orders and policies are made up, and the connectors use a
> demo store.

## Architecture

```
Customer (browser mic)  --PCM audio / WebSocket-->  Voice gateway (FastAPI on Cloud Run)  <--Live session-->  Gemini Live API
                                                          |  ADK agent: every action is a tool
                                                          v
Supervisor console (React, Firebase Hosting) <--WS--> permission check (Auto / Approval / Copilot / Off, OTP)
                                                          |                         |
                                         Agent Runtime: Sessions + Memory Bank     Firestore (orders, SOPs, settings)
                                                                                    |
                                                          Pub/Sub --> BigQuery (call log + audit, with agent identity)
                                                                                    ^
Manager (Gemini Enterprise app) --> Insights agent + SOP Manager (ADK on Agent Runtime, own Agent Identity)
```

| Piece | Google technology |
|---|---|
| Real-time voice (sub-second replies, barge-in, mixed languages) | **Gemini Live API** (native audio) on Vertex AI, asia-south1 |
| Per-turn translation, mood, call summaries, test-call scoring, SOP drafts | **Gemini Flash** |
| Voice agent, Insights agent, SOP Manager | **Agent Development Kit (ADK)** |
| Remembering each caller across calls | **Agent Runtime Sessions + Memory Bank** |
| Agents deployed with their own principal | **Agent Runtime** + **Agent Identity** |
| Manager-facing agents (Insights, SOP Manager) | **Gemini Enterprise** app |
| Voice gateway + REST/WebSocket API | **Cloud Run** |
| Customers, orders, SOP versions, settings | **Firestore** |
| Call log and tool audit trail | **Pub/Sub → BigQuery** |
| Console and customer page | **Firebase Hosting** |
| Secrets, logs | Secret Manager, Cloud Logging, Cloud Scheduler (nightly demo reset) |

## Repo layout

```
backend/            FastAPI voice gateway (Cloud Run)
  app/main.py         /ws/call (customer audio), /ws/console (supervisor), /ws/sop (Train Saathi), REST
  app/live_session.py Gemini Live session per call: barge-in, latency, language, Copilot hand-off / hand-back
  app/agent.py        ADK agent: instructions, glossary, tools
  app/tools/          one file per connector; every tool goes through app/permissions.py
  app/permissions.py  Auto / Approval / Copilot / Off, limits, OTP gate, audit log
  app/sops.py         SOP versions, drafts, publish (tests required or override), rollback, audit
  app/memory.py       Memory Bank recall / write
  app/dashboard.py    dashboard tiles: resolution, cost per resolved call, revenue saved
  scripts/            seed / export the demo data, test scripts
  tests/              pytest (no Gemini or Firestore needed)
frontend/           React + Vite + TypeScript: Customer, Console, Settings, Integrations, SOPs, Dashboard, Insights, Test Call Lab
insights_agent/     Insights agent (ADK) + Agent Runtime deploy + Gemini Enterprise registration
sop_manager/        SOP Manager agent ("Train Saathi" by voice or text)
testlab/            Test Call Lab: personas, text + voice engines, scoring, "Call Saathi yourself" sandbox
data/seed.json      fictional NutriPunch demo data
infra/              gcloud scripts: setup, deploy, nightly reset, teardown
docs/               API.md (backend ↔ frontend contract), DEMO_SCRIPT.md, UI_SPEC.md
```

## Run locally

Needs Python 3.11+, Node 20+, and a Google Cloud project with Vertex AI, Firestore (Native) and Pub/Sub enabled.

```bash
cp .env.example .env                       # fill in your project id; never commit .env
gcloud auth application-default login      # Vertex AI, Firestore, Pub/Sub, BigQuery from your machine

# terminal 1: backend on :8080
cd backend && python3.11 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m scripts.seed --reset   # load the fictional demo data into Firestore
.venv/bin/uvicorn app.main:app --port 8080

# terminal 2: frontend on :5173 (proxies /api and /ws to :8080)
cd frontend && npm install && npm run dev
```

Open http://localhost:5173/call (customer) and http://localhost:5173/console (supervisor). Use Chrome with headphones.
Locally no access code is needed (it is only set on the deployed backend).

Tests: `cd backend && .venv/bin/python -m pytest`. Test Call Lab from the command line:
`cd backend && .venv/bin/python -m scripts.run_testlab p1 p3` (text engine, tools in dry-run).

Deploying to your own project: see `infra/README.md` (`infra/setup.sh`, `deploy_backend.sh`,
`deploy_frontend.sh`, `insights_agent/deploy.py`, `teardown.sh`).

## Credits

Built for **Hack2skill "Build with Gemini"** (PS 03: Customer & Frontline Voice Agents) by **Team Parth**.
