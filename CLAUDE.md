# Saathi — build brief for Claude Code

Read this whole file before writing code. It is the single source of truth for the prototype.
Supporting files: `docs/UI_SPEC.md` (screens), `design/mockups/*.dc.html` (approved UI, match it),
`data/seed.json` (demo data), `docs/DEMO_SCRIPT.md` (the two calls the demo must nail).

## 1. What we are building

Saathi is a real-time **voice agent for Indian D2C brands**. It answers customer calls in the caller's
own language (Hinglish, Tanglish/Tamil-English, Hindi, English), takes real actions in connected
systems within the brand's SOPs and permissions, works with a human on hard calls (Copilot), and then
takes the call back (hand-back).

- Hackathon: "Build with Google Gemini", **PS 03 Customer & Frontline Voice Agents**.
- Judging: Gemini Enterprise capability 25%, product quality 25%, use case 20%, innovation/presentation 20%, social posts 10%.
- Deliverable: working prototype + **1–2 minute demo video**. Prototype due **6 Dec 2026** (confirm on the dashboard).
- Budget: **$100 Google Cloud credits**; target spend < $60. Build on free tiers, pay only for final runs.
- Demo brand is fictional: **DesiFuel** (Indian nutrition D2C). All data is fictional. Do NOT use any real
  company's code, data, names or internal documents.

### Goal
Every customer call resolved in the caller's language, with a human always in control.

### The submitted deck already promises these — the build MUST show each one
1. Gemini Live API (native audio): sub-second replies, interruptions, mixed languages, noise.
2. ADK agent; every action is a tool; **Agent Runtime (formerly Agent Engine) Sessions + Memory Bank** remember each caller.
3. Rules in code, not in the prompt: each action is Auto / Approval / Copilot / Off. **Agent Identity + Agent Gateway** in front of tool calls (fallback: BigQuery audit log with the agent identity, shown on the console).
4. **Insights agent registered in the Gemini Enterprise app** (manager asks "why did handoffs rise?", gets a draft SOP; SOPs in a Drive folder via connector).
5. Gemini Flash for summaries, test-call scoring, SOP drafts.
6. Integrations hub ("connect your apps"), retention without traps, OTP before risky actions, dispute alerts, follow-up message on the customer's channel, live latency, insights dashboard, Test Call Lab.

## 2. Architecture

```
Customer (browser mic page)  --audio WS-->  Voice gateway (FastAPI, Cloud Run)  <--Live session-->  Gemini Live API
                                                   |
                                             tool calls (ADK)
                                                   v
Supervisor console (React) <--WS/Firestore--> Tools + PERMISSION CHECK --reads/writes--> Firestore
                                                   |                                         |
                                       Agent Identity / Gateway (or audit log)        Pub/Sub -> BigQuery (call log)
                                                                                             ^
Manager (Gemini Enterprise app) --asks--> Insights agent (ADK on Agent Runtime) --queries----+
```

| Layer | Choice |
|---|---|
| Voice model | Gemini Live API, native-audio Live model (check the current model id in the docs; pricing assumed $0.005/min in, $0.018/min out) |
| Agent | Google ADK (Python), streaming/bidi agent with function tools |
| Memory | Agent Runtime Sessions + Memory Bank via ADK's Agent Platform session/memory services (verify class names in current ADK docs) |
| Backend | Python 3.11+, FastAPI, WebSockets, on Cloud Run (min instances 0, max 2) |
| Data | Firestore (Native mode) |
| Analytics | Pub/Sub → BigQuery; dashboard reads BigQuery (or Firestore aggregates if short on time) |
| Insights agent | ADK agent deployed to Agent Runtime, registered in the Gemini Enterprise app |
| Summaries/scoring | Gemini Flash |
| Frontend | React + Vite + TypeScript, deployed on Firebase Hosting |
| Secrets/logs | Secret Manager, Cloud Logging |

Dev tip: use a free-tier Gemini API key for development; switch to the Agent Platform (Vertex) endpoint for the final runs.

## 3. Repo layout to create

```
saathi/
  backend/
    app/main.py            # FastAPI: /ws/call (customer audio), /ws/console (supervisor), REST for settings/approvals
    app/live_session.py    # Gemini Live session per call, barge-in, latency timing, language tagging
    app/agent.py           # ADK agent: system prompt, glossary, tool registration, get_sop
    app/tools/             # one file per tool group; ALL go through permissions.py
    app/permissions.py     # mode check (auto/approval/copilot/off), limits, OTP gate, audit log
    app/memory.py          # Sessions + Memory Bank read at start, write at end
    app/retention.py       # reason -> one offer logic; upsell rule
    app/triggers.py        # sentiment x2, dispute words, no-SOP -> Copilot
    app/store.py           # Firestore access
    app/analytics.py       # Pub/Sub publish of call records
    scripts/seed.py        # loads data/seed.json into Firestore; --reset
    Dockerfile
  insights_agent/          # ADK agent for Agent Runtime + registration script for Gemini Enterprise app
  testlab/                 # persona runner: second Live session plays the customer; Flash scores transcript
  frontend/
    src/pages/Customer.tsx  Console.tsx  Copilot.tsx  Settings.tsx  Dashboard.tsx  Insights.tsx  TestLab.tsx
    src/lib/ws.ts  audio.ts (mic capture 16 kHz PCM, playback 24 kHz, noiseSuppression+echoCancellation)
  data/seed.json
  infra/ (gcloud scripts: enable APIs, Firestore, Pub/Sub, BigQuery table, budget alerts, deploy)
```

## 4. Functional requirements

### FR1 Voice loop
- Browser mic → 16 kHz PCM over WebSocket → backend → Gemini Live (native audio in/out). Use getUserMedia with `noiseSuppression: true, echoCancellation: true`.
- Opening line, in the caller's language: the call is recorded and handled by an AI assistant.
- Barge-in: when the caller speaks, stop playback within 300 ms and mark the AI turn "interrupted".
- Reply in the language of the caller's latest turn. The console shows an English translation of every turn.
- Measure latency per turn (end of caller speech → first audio byte back); show it in ms. Target median < 1 s.
- At call start, preload by phone number: customer, orders, subscriptions, and Memory Bank memories. At call end, write new memories.
- Cap calls at 5 minutes.

### FR2 Tools and modes (every tool passes `permissions.check()` first)

| Tool | What it does (mock) | Default mode |
|---|---|---|
| get_orders | Orders + status for the caller | Auto |
| search_policy | Policy text + ID (cite the ID) | Auto |
| update_address | Change address if not packed; OTP first | Approval |
| create_return | Return/exchange within window; pickup slot | Auto |
| skip_subscription | Skip 1–3 months or change frequency | Auto |
| cancel_subscription | Needs reason logged + one offer made + OTP | Auto |
| add_to_next_box | One-time item in next delivery (upsell) | Auto |
| refund_order | ≤ ₹1,500 Auto, above → Approval; OTP first | Rule-based |
| create_cod_order | New cash-on-delivery order | Auto |
| send_payment_link | UPI payment link on the customer's channel | Auto |
| send_otp / verify_otp | 6-digit code (mock; code shown on console) | Auto |
| send_followup | Message on the customer's channel (mock) | Auto |
| create_ticket | Ticket, tags, summary | Auto |
| handoff_to_human | Switch call to Copilot | Auto |

Mode behaviour: **Auto** runs; **Approval** queues it in `approvals`, AI says it is checking, resumes < 2 s after Approve;
**Copilot** hands the call to a human; **Off** returns "not allowed" and the AI offers a handoff.
Modes and limits are edited on the Settings screen and apply on the next tool call.
Integrations screen: 6 mock connectors (store, subscriptions, payments, shipping & returns, messaging, helpdesk); switching one off removes its tools.
Risky actions (refund, cancel, address change) require `verify_otp` success in the same call; caller ID alone is NOT verification.
Never ask for card numbers or UPI PINs; mask OTPs and phone numbers in transcripts.
Copilot triggers: negative sentiment twice in a row; dispute words ("chargeback", "bank complaint", "consumer court", "consumer forum"); no SOP for the intent.

### FR3 SOPs and knowledge
6 SOPs (orders, address, subscriptions+retention, returns, refunds, new orders+upsell), ~12 policies with IDs, a ~50-entry glossary (places, pincodes, couriers, products) in the system prompt. Agent loads only the needed SOP via `get_sop(area)`.

### FR4 Retention and upsell
Cancel intent → ask the reason once → ONE matched offer: too much product → skip/frequency; too expensive → discount within limit; not working → usage tip or swap; forgot the charge → explain + offer skip. "Just cancel" or a repeat → cancel immediately. Never more than one offer (India's dark-patterns guidelines ban subscription traps).
Upsell: max one per call, only after the request is solved and mood is neutral/positive, never on an escalated call.
Log save/upsell/cancel with reason and ₹ value (feeds "revenue saved").

### FR5 Supervisor console
Live calls list; transcript with language tags, translation, latency, tool-call chips with policy IDs; memory strip; mood + dispute risk; approval card (Approve/Reject); Listen / Whisper / Take over; Copilot panel (English summary, suggested reply, prepared action, Hand back). Hand back resumes the same session with a note of the human's decision.

### FR6 Dashboard + Insights
Tiles: resolved by AI %, calls, median latency, approvals · handoffs, revenue saved, Gemini cost per call. Panels: why customers called, languages, retention, recent calls. Seed 30 synthetic past calls.
Insights agent: ADK on Agent Runtime, registered in the Gemini Enterprise app; answers over BigQuery call log; drafts an SOP from human-resolved calls; SOP docs in a Drive folder connected to the app.

### FR7 Test Call Lab (could-have; cut first if late)
Second Gemini Live session plays a persona against Saathi with tools in dry-run; Gemini Flash scores: right tool+mode, policy followed, language, handoff when needed, offer within limits. Show pass/fail per persona.

## 5. Build order (one block per day; both demo calls must run end to end by end of Day 4)
1. Setup: GCP project, budget alerts ($25/50/75/90), APIs, Firestore, seed data, request Gemini Enterprise trial. Gemini Live hello-world in Hinglish and Tamil-English (check recognition, voice, latency).
2. Voice loop + ADK agent + 14 tools + get_sop/search_policy/glossary + caller preload.
3. permissions.py, OTP gate, Settings + Integrations screens, approval queue in console; Agent Identity + Gateway (half-day timebox, else audit-log fallback).
4. Copilot panel, Take over, Hand back, retention + upsell + dispute triggers, Memory Bank read/write. Run both demo calls.
5. Pub/Sub → BigQuery, dashboard, 30 synthetic calls, Insights agent on Agent Runtime + Gemini Enterprise registration.
6. Polish, rehearse, record video with background noise; optional Test Call Lab clip.

## 6. Guardrails
- Permission check lives in the tool layer; the prompt can never bypass Approval/Off.
- Cloud Run max instances 2; 5-minute call cap; Test Call Lab runs sparingly (2 Live sessions each).
- Delete the Agent Runtime deployment and stop services after judging (13 Dec).
- Keep secrets in Secret Manager; never commit keys.

## 7. Done means
Both scripted calls (docs/DEMO_SCRIPT.md) pass 3 rehearsals in a row; median latency < 1 s; correct tool + mode 10/10;
every item in the demo checklist visible in the video; UI matches design/mockups.
