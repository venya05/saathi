# Demo checklist: what is mocked vs live, per page

One switch controls all sample data: **`VITE_USE_MOCKS`** (default on). `VITE_USE_MOCKS=0 npm run dev` (or set it in
`.env.local`) makes every page talk only to the backend in `docs/API.md`. Sample data lives in `src/mocks/`; pages
show a **"Sample data" / "Sample call"** pill whenever they are showing it.

There are two kinds of mock:
- **Mock-first (`mockable()`):** while mocks are on, the page uses sample data even if the backend is up.
  These are the endpoints that weren't built yet. To switch one page to live data, replace `mockable(...)` with `api(...)` in that page (or turn mocks off).
- **Live-first (`liveOrMock()`, `useConsole()`):** the page always tries the backend first and uses sample data only if
  the backend can't be reached and mocks are on. These need no change when the backend is running.

Backend routes present as of `96ea79a`: `/healthz`, `/api/customers/demo`, `/api/settings*`, `/api/integrations*`,
`/api/approvals`, `/api/calls`, `/api/audit`, `/api/testlab/*`, `/ws/call`, `/ws/console`, `/ws/listen/{call_id}`.

| Page | Route | Data source | Mode now | Backend ready? | To go live |
|---|---|---|---|---|---|
| Customer call | `/call` | `/ws/call`, `GET /api/customers/demo` | **Live only** (no mock). With no backend the caller list falls back to Ramesh only and "Call DesiFuel" shows an error | Yes | Nothing to change. Needs the backend for both demo calls |
| Live calls (Console) | `/console` | `/ws/console`; **Listen** → `/ws/listen/{call_id}` | **Live-first.** If the socket can't connect within 1.5 s and mocks are on, it plays the scripted Call 1 + Call 2 (`mocks/console.ts`) | Yes | Nothing to change. Start the backend; reload the tab if it fell back to the script earlier (the fallback sticks for that tab) |
| Copilot | `/copilot` | `/ws/console` (`take_over`, `run_prepared`, `hand_back`) | **Live-first**, same feed as Console | Yes | Nothing to change |
| Settings | `/settings` | `/api/settings*`, `/api/integrations*` | **Live-first** (`liveOrMock`). Sample: Publish applies in the tab only | Yes | Nothing to change |
| Dashboard | `/dashboard` | `GET /api/dashboard?range=` | **Mock-first** (`mocks/dashboard.ts`) | No route yet | `pages/Dashboard.tsx`: `mockable` → `api` |
| Test Call Lab | `/testlab` | `GET /api/testlab/personas`, `POST /api/testlab/run` (`engine: "text"`), `GET /api/testlab/runs/{id}` (polled every 2 s), `GET /api/testlab/runs?limit=1` (opens the latest run) | **Live only** (no mock, ignores `VITE_USE_MOCKS`). Needs the backend | Yes | Done. Checked with one text-mode run (p5 New COD order: 5/5 checks, Pass) |
| SOPs + Train Saathi | `/sops` | `/api/sops*`, `/api/policies*`, `/api/glossary*`, `/api/sop_audit`, `/ws/sop` | **Mock-first** (`mocks/sops.ts`, scripted SOP Manager) | No routes yet | `lib/sop.ts`: REST wrappers `mockable` → `api`; `connectSop()` drop the `USE_MOCKS` branch. The editor's test polling reads `/api/testlab/runs/{id}` via `mockable` in `pages/SOPs.tsx` |
| Insights | `/insights` | `POST /api/insights/ask`, `POST /api/insights/draft_sop` | **Mock-first** (`mocks/insights.ts`); starts with the sample conversation | No routes yet | `pages/Insights.tsx`: 2 × `mockable` → `api`; drop the pre-filled sample turn |

## Fields the frontend reads that `docs/API.md` doesn't list yet (all optional)
- Test Call Lab run results: `call_id` while a **voice** persona is running (enables "Listen to the call"; the backend registers the call but doesn't return its id yet).
- `POST /api/insights/ask`: `draft_topic`. `POST /api/insights/draft_sop`: `area`, `calls`.
- Glossary entries: `slug` (else derived from `term`). `/ws/sop` query also sends `role`.

## Demo script coverage (`docs/DEMO_SCRIPT.md`)
Checked end to end in headless Chrome with the scripted console feed (all 33 on-screen checks pass):

| Segment | Page(s) | On screen | Needs the backend for the video? |
|---|---|---|---|
| Hook | Customer | "Answered in N ms" for the opening line, then "Last reply in N ms" | **Yes**: real voice + latency |
| Call 1 Ramesh | Customer + Console | consent line, interruption tag, POL-SHIP-03 chip, OTP code, approval card → Approve → "Ho gaya" + WhatsApp follow-up, Memory Bank strip, permission log with `saathi-voice@desifuel` | **Yes** for the real call; the script covers the console |
| Call 2 Priya | Customer + Console + Copilot | skip `₹1,798 saved`, `add_to_next_box +₹899 upsell`, OTP verified, refund → Copilot, Take over → summary / suggested reply (POL-REF-02) / prepared refund → Approve refund → Hand back → Tamil-English confirmation, follow-up, ticket closed | **Yes** for the real call |
| Train Saathi | SOPs | spoken/typed rule → clarifying question → Live v1 → Draft v2 diff → 6/6 tests → Publish → Live v2 | No (scripted). Mic needs permission; with mocks the mic's "audio" always transcribes to the demo sentence |
| Proof | Settings, Dashboard, (Gemini Enterprise app) | modes, AI resolution %, revenue saved, cost per call | Settings: backend or sample. Dashboard: sample. Insights in the Gemini Enterprise app is outside this frontend |

## Known gaps
- **Listen** is wired to `/ws/listen/{call_id}` (plays the PCM16 24 kHz frames; listen only, no talk-back yet).
  Console: enabled on any live call; disabled on the scripted sample calls (no audio). Checked with a stubbed socket
  (frames play, Stop closes the socket) and a 4404 for an unknown call through the dev proxy; not yet on a real voice call.
  Test Call Lab: "Listen to the call" stays disabled for text runs (no audio) and until a running voice result carries `call_id`.
- Dev proxy: the backend port comes from `BACKEND_PORT` (default 8080). A dev server started with another `BACKEND_PORT`
  shows "Bad Gateway" on live pages if nothing listens there.
- **+ New persona** (Test Call Lab) is disabled; personas are defined in `testlab/`.
- Console's "Resolved by AI today" mini-stat shows "–" until a call in the list has ended.
