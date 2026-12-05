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
- Deliverable: working prototype + **1–2 minute demo video**. Prototype due **6 Dec 2026**; target: everything built by **4 Dec**.
- Budget: **$100 Google Cloud credits**; target spend < $60. Build on free tiers, pay only for final runs.
- Demo brand is fictional: **NutriPunch** (Indian nutrition D2C). All data is fictional. Do NOT use any real
  company's code, data, names or internal documents.

### Goal
Every customer call resolved in the caller's language, with a human always in control.

### Product principle (6 Dec)
**Saathi's behaviour comes from the brand's SOP; what it may do comes from Settings. Code only enforces permissions,
OTP and safety.** E.g. the cancel flow (what to ask, explain, offer) is in the subscriptions SOP; whether
`cancel_subscription` runs, needs approval or goes to a teammate is its Settings mode; code adds only the OTP rule
and a loop cap (max 3 retention offers per call, never refuse a cancellation the caller insists on).

### The submitted deck already promises these — the build MUST show each one
1. Gemini Live API (native audio): sub-second replies, interruptions, mixed languages, noise.
2. ADK agent; every action is a tool; **Agent Runtime (formerly Agent Engine) Sessions + Memory Bank** remember each caller.
3. Rules in code, not in the prompt: each action is Auto / Approval / Copilot / Off. **Agent Identity + Agent Gateway** in front of tool calls (fallback: BigQuery audit log with the agent identity, shown on the console).
4. **Insights agent registered in the Gemini Enterprise app** (manager asks "why did handoffs rise?", gets a draft SOP; SOPs in a Drive folder via connector).
5. Gemini Flash for summaries, test-call scoring, SOP drafts.
6. Integrations hub ("connect your apps"), retention without traps, OTP before risky actions, dispute alerts, follow-up message on the customer's channel, live latency, insights dashboard, Test Call Lab.
7. **SOP Manager (added 2 Dec):** agents train Saathi by talking to it (voice or text, any language). It drafts a new SOP version, runs tests on the draft, and publishes with rollback. See FR8.

### Decisions already made during the build (2 Dec)
- Google Cloud project id: `saathi-prototype-516418`. Firestore (Native) in `asia-south1`. Gemini key in Secret Manager as `gemini-api-key` (the AI Studio key is on prepaid billing with ₹0 and is NOT used).
- All Gemini calls go through **Vertex AI / Agent Platform** in `asia-south1`, billed to the GCP credits (₹28,569 welcome credit + ₹9,523 hackathon credit, expiring 30 Dec 2026).
- Live model: `gemini-3.8-live` (stable). Translation/summaries: `gemini-3.5-flash` (Flash-Lite in Mumbai gave quota errors), with fallback to the global endpoint.
- ADK 2.15.1, `google-genai` 2.34.0; live calls via `Runner.run_live`.
- Measured on the first real call: median reply 811 ms, barge-in caught, ~$0.011 per 40 s call.
- Gemini Enterprise app "Saathi Insights" exists (30-day trial, Preview works). Workforce identity setup fails because the project has no organization, so register agents as the admin and test in Preview.
- Keep the "Last reply in N ms" line on the Customer page.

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
    app/retention.py       # safety only: 3-offer loop cap, upsell rule (offers come from the SOP)
    app/triggers.py        # sentiment x2, dispute words, no-SOP -> Copilot
    app/store.py           # Firestore access
    app/analytics.py       # Pub/Sub publish of call records
    scripts/seed.py        # loads data/seed.json into Firestore; --reset
    Dockerfile
  insights_agent/          # ADK agent for Agent Runtime + registration script for Gemini Enterprise app
  sop_manager/             # ADK SOP Manager agent (FR8), also registered in the Gemini Enterprise app
  testlab/                 # persona runner: second Live session plays the customer; Flash scores transcript
  frontend/
    src/pages/Customer.tsx  Console.tsx  Copilot.tsx  Settings.tsx  SOPs.tsx  Dashboard.tsx  Insights.tsx  TestLab.tsx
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
| cancel_subscription | Cancels; what to ask/offer first comes from the subscriptions SOP; OTP per Settings | Copilot |
| add_to_next_box | One-time item in next delivery (upsell) | Auto |
| refund_order | ≤ ₹1,500 Auto, above → Approval; OTP first | Rule-based |
| send_replacement | Replacement order for a damaged item (used by the new SOP) | Approval |
| create_cod_order | New cash-on-delivery order | Auto |
| send_payment_link | UPI payment link on the customer's channel | Auto |
| send_otp / verify_otp | 6-digit code (mock SMS on the customer page; console sees ••••13) | Auto |
| send_followup | Message on the customer's channel (mock) | Auto |
| create_ticket | Ticket, tags, summary | Auto |
| handoff_to_human | Switch call to Copilot | Auto |

Mode behaviour: **Auto** runs; **Approval** queues it in `approvals`, AI says it is checking, resumes < 2 s after Approve;
**Copilot** hands the call to a human; **Off** returns "not allowed" and the AI offers a handoff.
Modes and limits are edited on the Settings screen and apply on the next tool call.
Integrations screen: 6 mock connectors (store, subscriptions, payments, shipping & returns, messaging, Tickets (built in) — id `helpdesk`); switching one off removes its tools.
Risky actions (refund, cancel, address change) require `verify_otp` success in the same call; caller ID alone is NOT verification.
Never ask for card numbers or UPI PINs; mask OTPs and phone numbers in transcripts.
Copilot triggers: negative sentiment twice in a row; dispute words ("chargeback", "bank complaint", "consumer court", "consumer forum"); no SOP for the intent.

### FR3 SOPs and knowledge
6 SOPs (orders, address, subscriptions+retention, returns, refunds, new orders+upsell), ~12 policies with IDs, a ~50-entry glossary (places, pincodes, couriers, products) in the system prompt. Agent loads only the needed SOP via `get_sop(area)`.

### FR4 Retention and upsell
Retention follows the brand's subscriptions SOP (6 Dec, live v2): ask the reason and explain the charge; too much product → skip / pause 1–3 months; didn't know about the charge → benefits (price saving, free delivery, pre-debit notice 24 h before each charge) + skip; too expensive → one-time discount within the limit; still wants to cancel → `cancel_subscription`, whose Settings mode decides the rest. Code-level safety only: at most 3 retention offers per call, never refuse a cancellation the caller insists on (India's dark-patterns guidelines ban subscription traps).
Upsell: max one per call, only after the request is solved and mood is neutral/positive, never on an escalated call.
Log save/upsell/cancel with reason and ₹ value (feeds "revenue saved").

### FR5 Supervisor console
Live calls list; transcript with language tags, translation, latency, tool-call chips with policy IDs; memory strip; mood + dispute risk; approval card (Approve/Reject); Listen / Whisper / Take over; Copilot panel (English summary, suggested reply, prepared action, Hand back). Hand back resumes the same session with a note of the human's decision.

### FR6 Dashboard + Insights
Tiles: resolved by AI %, calls, median latency, approvals · handoffs, revenue saved, Gemini cost per call. Panels: why customers called, languages, retention, recent calls. Seed 30 synthetic past calls.
Insights agent: ADK on Agent Runtime, registered in the Gemini Enterprise app; answers over BigQuery call log; drafts an SOP from human-resolved calls; SOP docs in a Drive folder connected to the app.

### FR8 SOP Manager — train Saathi by talking (MUST)
- Agents/managers talk to the SOP Manager freely, voice or text, any language (e.g. "Jab customer bole parcel damaged hai aur amount ₹500 se kam hai, photo mat maango, seedha replacement bhej do").
- ADK agent (Gemini Flash) with tools: `list_sops`, `read_sop`, `read_settings`, `propose_sop_change` (structured before/after diff), `save_draft_version` (never touches live), `run_draft_tests` (Test Call Lab personas related to the change + regression personas, against the draft only), `publish_draft` (role-checked; requires a passing test run), `rollback_sop`.
- Asks a clarifying question when ambiguous. Flags conflicts with policies and with Settings action modes: an SOP can NEVER grant more permission than Settings allows.
- Versions: each SOP has live + drafts + history (`sop_versions`); audit log (`sop_audit`): who asked, request text, diff, test result, publish time. `get_sop()` returns only the live version; a publish applies from the next call.
- Setting: whether agents can publish directly or need a manager's approval. Tests before publishing are always required.
- Surfaces: console SOPs page (Train Saathi chat panel, mic + text) and a second agent registered in the Gemini Enterprise app. Insights-agent SOP drafts enter the same draft flow.
- Endpoints: WebSocket chat for the console; REST for SOP/policy/glossary CRUD and versions. Document in docs/API.md.

### FR7 Test Call Lab (MUST — also powers FR8 draft tests)
Second Gemini Live session plays a persona against Saathi with tools in dry-run; Gemini Flash scores: right tool+mode, policy followed, language, handoff when needed, offer within limits. Show pass/fail per persona.

## 5. Build order (two Claude Code sessions in parallel; full scope by 4 Dec)
Session 1 owns backend/, infra/, insights_agent/, sop_manager/, testlab/, data/. Session 2 owns frontend/ only. Keep docs/API.md current; it is the contract between them.
- **2 Dec (done):** setup, voice loop on Vertex (gemini-3.8-live, asia-south1).
- **2 Dec tonight:** S1: greeting ≤ 2 s (pre-warm), turn detection that waits out short pauses, seed fix (Ramesh has only #4417 open), 15 tools behind permissions.check(), OTP gate, get_sop, search_policy, glossary. S2: all 9 screens from design/mockups with sample data.
- **3 Dec:** S1: approval queue, Copilot, Take over, Hand back, whisper, retention + one upsell, dispute triggers, Memory Bank, SOP versions + SOP Manager (FR8). S2: screens on live data; Train Saathi panel with diff, inline tests, version history. Both demo calls end to end.
- **4 Dec:** S1: Pub/Sub → BigQuery logging, 30 synthetic calls, Test Call Lab runner, Insights agent + SOP Manager on Agent Runtime and registered in the Gemini Enterprise app, Agent Identity + Gateway (half-day limit, else audit log), deploy to Cloud Run + Firebase Hosting. S2: Dashboard, Insights, Test Call Lab on live data. Evening: rehearse, record.
- **5–6 Dec:** fixes only, re-record, submit.

## 6. Guardrails
- Permission check lives in the tool layer; the prompt can never bypass Approval/Off.
- Cloud Run max instances 2; 5-minute call cap; Test Call Lab runs sparingly (2 Live sessions each).
- Finale is 18–19 Dec. Delete the Agent Runtime deployments and stop services on 21 Dec (`infra/teardown.sh`); keep the demo working through 20 Dec.
- Keep secrets in Secret Manager; never commit keys.

## 7. Done means
Both scripted calls (docs/DEMO_SCRIPT.md) pass 3 rehearsals in a row; median latency < 1 s; correct tool + mode 10/10;
every item in the demo checklist visible in the video; UI matches design/mockups.
