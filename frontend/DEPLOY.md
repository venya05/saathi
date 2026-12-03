# Deploying the frontend (Firebase Hosting + backend on Cloud Run)

The frontend is a static build (`frontend/dist`) served by Firebase Hosting. The pages call the backend on Cloud Run
**directly**, REST and WebSockets alike, because Firebase Hosting rewrites can't carry WebSockets. So the build must
know the backend's URL.

## Environment variables (build time)

Vite bakes these into the bundle at `npm run build`; changing one means rebuilding.

| Variable | Production value | What it does |
|---|---|---|
| `VITE_API_BASE` | **Required.** The Cloud Run service URL, e.g. `https://saathi-backend-xxxx.a.run.app` (no path; a trailing `/` is ignored) | REST (including the `/api/health` check) goes to `${VITE_API_BASE}/api/…`; WebSockets go to the same host with `https://` → `wss://` (`http://` → `ws://`). **Empty = same origin**: that's the dev setup, where the Vite proxy forwards `/api`, `/healthz` and `/ws` to the local backend (`BACKEND_PORT`, default 8080). |
| `VITE_USE_MOCKS` | not needed (ignored) | Dev server only. A production build **never** uses sample data, whatever this says. `VITE_USE_MOCKS=0 npm run dev` turns the dev fallbacks off. |

Use the `https://` URL. The page is served over HTTPS, so an `http://` backend would be blocked as mixed content
(loopback `127.0.0.1` is the only exception, which is why the local check below works).

## Build

```bash
cd frontend
npm ci
VITE_API_BASE=https://saathi-backend-xxxx.a.run.app npm run build   # → frontend/dist (tsc -b, then vite build)
```

`firebase.json` at the repo root already serves `frontend/dist` with an SPA rewrite (`** → /index.html`), so deep
links like `/sops?area=refunds` load. Deploy from the repo root: `firebase deploy --only hosting`.

## What `infra/deploy_frontend.sh` must pass in (Session 1)

- `VITE_API_BASE="$API_BASE"`: the Cloud Run URL (`gcloud run services describe … --format 'value(status.url)'`),
  which is always `https://`. **The script already does this.**
- `VITE_USE_MOCKS=0`: no longer needed (production builds ignore it). Harmless to keep.
- Run `npm run build` from `frontend/` after every backend URL change; nothing is read at runtime.

And on the backend side (`infra/deploy_backend.sh`), for the deployed page to work:

1. **`CORS_ORIGINS`** must list the exact Hosting origins: `https://<project>.web.app`,
   `https://<project>.firebaseapp.com`, plus any custom domain. Already set by the script. If an origin is missing,
   the browser blocks every REST call and the page shows **"Backend offline"**: from inside the page a CORS refusal
   looks the same as a server that's down. (Checked: a production build on `http://localhost:4173` against the local
   backend, whose `.env` allows only `http://localhost:5173`, shows the banner on every page.)
2. `/api/health` stays public (no auth) and covered by CORS: the banner polls it. (Not `/healthz`: on Cloud Run that
   path is reserved by Google's front end, which answers with its own 404 page. The frontend falls back to `/healthz`
   only when `/api/health` is 404, i.e. a local backend started before the route existed.)
3. `--allow-unauthenticated` (set), and a request `--timeout` above the 5-minute call cap (set: 900 s). Long-lived
   sockets (`/ws/console`, `/ws/sop`) are closed at the timeout and the pages reconnect by themselves.
4. **Risk to check: `--max-instances 2` with an in-process console hub** (`backend/app/hub.py`: "Single Cloud Run
   instance per demo is enough"). If the customer's `/ws/call` lands on one instance and the console's `/ws/console`
   on the other, the console never sees the call. `--session-affinity` doesn't help (they're different browsers).
   For the recording, `--max-instances 1` is the safe setting.

## Demo access code + daily voice cap (deployed backend, `a747bb0`)

The deployed backend sets `DEMO_ACCESS_CODE`; actions that spend Gemini money need it (docs/API.md). The frontend
needs **no build setting** for this: it asks when the server says so.

- **One-time prompt.** The first time the server answers 401 `access_code` (REST) or closes a socket with **4401**,
  a "Demo access code" dialog opens. The code is kept in this browser (`localStorage["saathi.demo_code"]`) and the
  action is retried (REST) or the socket reconnects (`/ws/sop`, `/ws/console`, Listen, the `/call` pre-warm). A wrong code is cleared and
  the dialog comes back ("That code did not work."); Cancel gives up with the server's message.
- **Sent on:** every REST call as `X-Demo-Code` (other routes ignore it), and `?code=` on `/ws/call` (including the
  pre-warm socket), `/ws/sop`, `/ws/console` (`6b5a883`) and `/ws/listen/{call_id}` (`1219ab9`). Nothing is sent until a code has been entered, so the local backend (no code) never
  shows the dialog.
- **Daily voice cap** (40/day): REST 429 `daily_limit` and `/ws/call` close **4429** show the server's message as is
  ("Today's demo voice calls are used up …"); on `/call` it shows as soon as the page pre-warms, and "Call NutriPunch"
  stops there.
- Calls are capped at 6 minutes by the server; the page has no limit of its own (`call_ended` `time_cap` shows
  "Call reached the time limit.").
- To change or forget the code in a browser: DevTools → Application → Local Storage → delete `saathi.demo_code`
  (it is also cleared automatically whenever the server rejects it).

Checked 3 Dec on a temporary backend with `DEMO_ACCESS_CODE=demo-test VOICE_CALLS_PER_DAY=0` (no voice: the cap
rejects `/ws/call` before any Gemini session): "+ New persona" → dialog → wrong code → dialog again → right code →
persona created (`POST` 401, 401, 200), then deleted; `/sops` with a stale stored code → dialog → SOP Manager
reconnects with `&code=`; `/call` with no code → pre-warm 4401 → dialog → pre-warm again with `&code=` → daily-limit
message; "Call NutriPunch" → same message, no call. No console errors.

## "Backend offline" banner

Every page (including `/call`) shows a red **Backend offline** banner when the backend can't be reached, with a
"Retry now" button. Pages never fall back to sample data in production.

- The banner checks `GET /api/health` at page load, again whenever a REST call can't reach the server (network error,
  CORS refusal, or a 502–504 from a proxy), and every 10 s while offline. It hides itself when the backend answers.
- Cold start: with min instances 0, the first request can take several seconds. The health check waits up to 15 s
  before it calls the backend offline, so a normal cold start shows no banner.

## Microphone (customer `/call` page) needs HTTPS

`getUserMedia` and `AudioWorklet` exist only in a secure context: `https://`, or `http://localhost` in dev. Firebase
Hosting is HTTPS, so nothing extra is needed there. Checked on a production build:

| Origin | Secure context | Mic (`getUserMedia`, fake device) | AudioWorklet | "Call NutriPunch" |
|---|---|---|---|---|
| `https://localhost:4443` (self-signed) | yes | track returned | loads | not pressed (no voice runs); page and pre-warm socket OK |
| `http://192.168.0.195:4180` (plain HTTP on a LAN IP) | no | `navigator.mediaDevices` missing | missing | stops before any socket: "The microphone needs a secure page. Open this site over https:// (or http://localhost in dev)." |

Notes:
- Opening the site on a phone over the LAN in dev (`http://<ip>:5173`) will **not** get the mic. Use the Firebase URL
  (or an HTTPS tunnel) for phone tests.
- The browser asks for mic permission on the first "Call NutriPunch". If it was denied, the page says
  "Microphone permission is needed for the call."; re-allow it in the site settings (the padlock).
- Both AudioContexts are created inside the click, as browser autoplay rules require. Checked in Chrome only.

## Check a production build locally

```bash
cd frontend
VITE_API_BASE=http://127.0.0.1:8080 npm run build
npx vite preview --port 4173 --strictPort          # http://localhost:4173
```

The local backend must allow that origin: start it with `CORS_ORIGINS=http://localhost:4173,…` (the default `.env`
allows only `http://localhost:5173`). `vite preview` reads `dist` once at start: restart it after a rebuild.

Checked 3 Dec (backend at `dee4b6b`, on a temporary `:8081` with the preview origin allowed): `/call`, `/console`,
`/copilot`, `/dashboard` (Today / 7 days / 30 days), `/insights`, `/settings`, `/sops` (SOPs / Policies / Glossary),
`/testlab`, plus every header link: live data on every page, sockets on `ws://127.0.0.1:8081/ws/{call,console,sop}`,
no failed requests, **no console errors**, no banner and no "Sample data" pill. Against `:8080` as it runs now
(CORS allows only `:5173`): the banner on every page, no sample data.

## Caching (optional, root `firebase.json`, Session 1)

Built assets have hashed names (`assets/index-<hash>.js`) and can be cached for a long time; `index.html` should
not be, so a redeploy shows up on the next load:

```json
"headers": [
  { "source": "/assets/**", "headers": [{ "key": "Cache-Control", "value": "public, max-age=31536000, immutable" }] },
  { "source": "/index.html", "headers": [{ "key": "Cache-Control", "value": "no-cache" }] }
]
```
