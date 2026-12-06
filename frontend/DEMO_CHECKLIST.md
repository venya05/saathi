# Demo checklist: what is mocked vs live, per page

**Production builds** (`npm run build`) never use sample data: they show a "Backend offline" banner instead. Deploying: see `DEPLOY.md`.

In the **dev server**, one switch controls all sample data: **`VITE_USE_MOCKS`** (default on). `VITE_USE_MOCKS=0 npm run dev` (or set it in
`.env.local`) makes every page talk only to the backend in `docs/API.md`. Sample data lives in `src/mocks/`; pages
show a **"Sample data" / "Sample call"** pill whenever they are showing it.

Every page is now live. The only mocks left are **live-first** (`liveOrMock()`, `useConsole()`: Console, Copilot,
Settings): the page always tries the backend first and uses sample data only if the backend can't be reached and mocks
are on. They need no change when the backend is running. (`mockable()`, the mock-first helper, was removed with the
last mock-first page, Insights.)

Backend routes present as of `f391feb`: `/healthz`, `/api/customers/demo`, `/api/settings*`, `/api/integrations*`,
`/api/approvals`, `/api/calls`, `/api/audit`, `/api/dashboard`, `/api/testlab/*` (incl. personas POST/DELETE),
`/ws/call`, `/ws/console`, `/ws/listen/{call_id}`, `/api/sops*`, `/api/policies*`, `/api/glossary*`, `/api/sop_audit`, `/ws/sop`,
and (`ef594a3`) `/api/insights/ask`, `/api/insights/draft_sop`.

**Dev server:** one server, from `frontend/`: `npm run dev -- --port 5174 --strictPort` (the proxy defaults to
the backend on `:8080`; set `BACKEND_PORT` only to point elsewhere). The backend must be restarted after Session 1
pulls in new routes (uvicorn runs without `--reload`).

| Page | Route | Data source | Mode now | Backend ready? | To go live |
|---|---|---|---|---|---|
| Customer call | `/call` | `/ws/call`, `GET /api/customers/demo` | **Live only** (no mock). Mic: browser noiseSuppression + echoCancellation, then RNNoise (WASM, bundled) — "Noise filter: on" shows on the page. With no backend the caller list falls back to Ramesh only and "Call NutriPunch" shows an error | Yes | Nothing to change. Needs the backend for both demo calls |
| Live calls (Console) | `/console` | `/ws/console`; **Listen** → `/ws/listen/{call_id}` | **Live-first.** If the socket can't connect within 1.5 s and mocks are on, it plays the scripted Call 1 + Call 2 (`mocks/console.ts`) | Yes | Nothing to change. Start the backend; reload the tab if it fell back to the script earlier (the fallback sticks for that tab) |
| Copilot | `/copilot` | `/ws/console` (`hello`, `take_over`, `agent_audio`, `say`, `run_prepared`, `hand_back`; incoming agent `whisper`); **Listen** → `/ws/listen/{call_id}` | **Live-first**, same feed as Console | Yes (`c63c666`) | Nothing to change. See "Take over + Whisper" below. Prepared **cancel_subscription** (`c827ffa`): card shows the plan, reason in words, the offer line ("Following the brand's SOP; Priya still wants to cancel"), OTP state (`prepared_action.otp_verified`; when false the teammate is told to confirm identity) and one-click **Confirm cancellation** → "Subscription cancelled". **Not checked on a live call yet** (needs a voice call where Priya still wants to cancel) |
| Settings | `/settings` | `/api/settings*`, `/api/integrations*` | **Live-first** (`liveOrMock`). Sample: Publish applies in the tab only | Yes | Nothing to change. 5 Dec seeded modes (checked live): address change **Auto**, new row "Pause a subscription (1–3 months)" **Auto**, "Cancel a subscription" **Copilot**. Safety limits has "A person's cost per resolved call" (₹60, feeds the Dashboard comparison). Integrations carry honesty labels (text only, frontend only): a line at the top ("Prototype: connectors write to a demo store with fictional data…"), "In production: …" under each name (Shopify / WooCommerce, Recharge / Appstle, Razorpay / Cashfree, Shiprocket / Delhivery, WhatsApp Business / SMS (DLT) / email), and a grey "Demo store (prototype)" pill on those five cards. "Tickets (built in)" is real: no pill, and its note reads "Optional: sync to Zendesk / Freshdesk". The "In production" names are keyed by `connector` id in `pages/Settings.tsx` (`IN_PRODUCTION`) |
| Dashboard | `/dashboard` | `GET /api/dashboard?range=today\|7d\|30d[&real_only=1]` | **Live only** (no mock). Opens on "Today"; if today has no calls yet it switches to "Last 30 days" on first load | Yes (business case `30e70a9`, 74 seeded calls) | Done. Checked on the deployed backend (5 Dec), 30d: 74 calls, AI 86%, resolution 86%, repeat calls 24%, revenue saved ₹12,586 (upsell shown apart as a bonus), ₹12.65/call; **Cost per resolved call** ₹14.63 Saathi vs ₹60 person (assumed, set in Settings) = 24%, est. saving ₹2,904 on 64 calls; "Sample data" badge; Sample / Repeat call tags per row; per-call cost, duration, resolved, saved. **"Real calls only"** (remembered per browser) sends `real_only=1`: the backend leaves sample calls out of everything (`54110a7`+). No real calls are stored yet, so it shows the empty state ("No calls yet in this range", Saathi cost "—"); make a real call before showing it on camera |
| Test Call Lab | `/testlab` | `GET/POST/DELETE /api/testlab/personas`, `POST /api/testlab/run` (`engine: "text"`), `GET /api/testlab/runs/{id}` (polled every 2 s), `GET /api/testlab/runs?limit=1` (opens the latest run); **Listen to the call** → `/ws/listen/{call_id}` | **Live only** (no mock). Needs the backend | Yes (`183fde6`) | Done. Checked with text runs only: p5 (5/5 Pass); a new persona made in the UI ("Late delivery, Hindi", 3/3 Pass), then deleted. "+ New persona" form: name, language, scenario; "Delete persona" on custom personas only |
| SOPs + Train Saathi | `/sops` | `/api/sops*`, `/api/policies*`, `/api/glossary*` (with `X-Saathi-Role` + `X-Saathi-Name`), `/ws/sop?by=&role=&area=`; editor tests poll `/api/testlab/runs/{id}` | **Live only** (no mock; `mocks/sops.ts` and `mocks/testlab.ts` removed). Needs the backend | Yes (`f391feb`) | Done. See "Train Saathi" below for what was checked |
| Insights | `/insights` | `POST /api/insights/ask`, `POST /api/insights/draft_sop` | **Live only** (no mock; `mocks/insights.ts` removed). Opens empty with three suggested questions | Yes (`ef594a3`) | Done. Checked: "Why did handoffs rise this week?" → answer (handoffs 3 → 7, damaged items on the Chennai route), 3 bullets, sources "call log (BigQuery)" + "SOPs", in ~10 s; "Draft an SOP for this" → *Damaged item, partial refund · v3*, 10 steps, "Drafted from 6 calls", 2 non-blocking conflicts shown; both buttons open `/sops?area=damaged_item_partial_refund`. The test draft was discarded (SOP back to Live v1, no draft) |

## Fields the frontend reads that `docs/API.md` doesn't list yet
None. The earlier ones (`call_id` and `median_latency_ms` on test results, `draft_topic`, `area`/`calls` on
`draft_sop`, glossary `slug`, `/ws/sop?role=`) are documented as of `183fde6`.

## Call history + recordings (Session 1 `6889675`; frontend `d6285b4`)
- **Call history** (`/calls`, top menu after Copilot): every finished call, newest first, from `GET /api/calls`
  (`limit=25`, **Load more** with `next_cursor`). Search box (debounced) sends `q` (name, customer id, reason,
  language, outcome, call id…). Table: customer (+ Sample / Test / ● Rec tags), date + duration, language, reason,
  handled by, outcome (Resolved green, Handed off red, No action / Caller hung up grey), cost. Click a row → the list
  narrows and the call opens on the right (`?call=<id>`, shareable): reason, handled by, duration, Gemini cost, median
  reply, English summary, then the full transcript (original + English line, language, latency, consent line,
  teammate lines), tool chips (same as Live calls), takeover / whisper / hand-back events, follow-ups, interruptions
  and end reason. Seeded sample calls say "No transcript is stored for this sample call."
- **▶ Play recording** (Call history and ended calls in Live calls): fetches a fresh signed URL
  (`GET /api/calls/{id}/recording`) when opened, and again if it expires mid-listen. Play/pause, timeline with
  saffron ticks at tool calls and takeover events, `mm:ss / mm:ss`, **1x / 1.5x / 2x**, "Recordings are kept for 30
  days". **Click any transcript line (or event)** to jump there; the line playing now has a saffron outline. 404 →
  "No recording for this call". Live calls → ended call also has **Open in Call history**.
- Checked against a fake backend in headless Chrome (list, search "priya", No-recording state, detail with turns /
  events / chips / follow-up, click a line → plays from 00:07 with that line highlighted, 2x moves the highlight on).
  **Backend live** (Session 1 `3fbe444`): Session 1 checked a Test Call Lab voice run's recording (43 s Opus, signed
  URL 200). Calls before that deploy have no transcript or recording ("No transcript was stored for this call…") and
  may show language "english". Test Call Lab voice runs and sandbox calls are recorded but are not listed in Call
  history. **Still to do by hand:** one new real call (Customer page → Live calls → Call history → Play) before
  recording the video; it needs the mic and the access code, so it wasn't done from here.
- **Screenshots:** the top menu gained "Call history", so the README screenshots show the old menu.

## Demo-recording fixes (Session 1 `91210f6`, `8c0caec`, `d39062c`)
- **"No action"** outcome (`no_action`: the caller hung up after the greeting, or the only action was rejected or
  blocked): Live calls cards say "Ended · no action", the ended-call totals say "Resolved: No action" (neutral, not
  green or red), Dashboard rows say "No action" in grey. Other outcomes unchanged.
- **Language tag** on live and ended calls is now the language the caller mostly spoke (server side; no frontend
  change).
- **Memory strip** shows the server's items only (at most 3, newest first, third person), capped at 3 in the UI too;
  a second `memory` event replaces the strip. The UI adds no record facts of its own.
- **Reset demo** now also clears the server's "Just ended" list and sends every open console a fresh `snapshot`,
  which the console treats as a full replace: "Just ended" empties with no refresh, in every open window. The window
  that pressed Reset also reloads its page data.

## Publish anyway, voice tests, "Call Saathi yourself" (Session 1 `cf34dd2`, `51d0e3e`, `e6f03ab`)
- **Publish anyway (SOPs editor):** if the latest tests on the draft passed, **Publish** works as before (green). If
  some failed or none ran, the button reads **Publish…** (saffron) and opens "2 of 3 test calls failed (see
  scorecards). Publish anyway?" (or "No test calls have run on Draft vN") with an optional note → `POST …/publish`
  `{override: true, note}`. The backend requires a note, so an empty box sends "No note given" (shown nowhere). A
  409 `tests_required` from a plain publish opens the same dialog with the server's numbers. The chat panel's
  Publish button does the same over `/ws/sop` (`publish` + `override`, `note`); saying "publish anyway" also works.
  After publishing, the editor says "Published with 1/3 tests passing. Live vN…", and the chat's "Live vN" card shows
  the label (saffron) and the note.
- **Version history** shows "Published with 2/3 tests passing" / "Published without tests" (+ the note) from
  `published_with_override`, `tests_passed`, `tests_total`, `override_note`. History entries carry those fields from backend
  revision 00014 (Session 1), so every published row shows its label.
- **Test Call Lab, voice mode:** a **Text (cheap) | Voice (~₹25 per test)** toggle above "Run all" (remembered per
  browser) sends `mode: "text" | "voice"`. Voice "Run all" asks first ("Run N voice test calls? About ₹…"). While a
  voice persona is calling, **Listen to the call** is enabled (the selected persona, else whichever one is calling:
  "Listen to <name>"). The daily voice cap's 429 is shown as the server words it.
- **Call Saathi yourself** (Test Call Lab, under Run all; live SOPs) and **Test by calling yourself** (SOPs → Train
  Saathi, next to Run tests; uses the open draft, or live if none): pick **Ramesh** or **Priya** → the call screen
  opens in a new tab as `/call?sandbox=1&customer_id=c01|c02[&sop_area&sop_version]` with a banner **"Sandbox: nothing
  real changes"** (who, which SOP version). It's a real voice call (counts against the daily cap, needs the access
  code). When it starts, the tab that opened it switches to the run: Test Call Lab opens it and selects **"You"**;
  the SOPs chat adds "Your test call as Ramesh on Draft v3: scored when you hang up…", then passed/failed with the
  failed checks. After hanging up, the call screen itself shows "Passed · N of M checks" and a scorecard link.
  "You" has **Call again** instead of "Run this test again".
  Customer ids are the seed ids c01 / c02 (`/api/customers/demo` returns the same `id`s from revision 00014).
- Checked against a fake backend in headless Chrome: history labels, the dialog text and the override POST body
  `{override: true, note}`, `mode: "voice"` in the run POST, the sandbox URL and the `/ws/call?prewarm=1&sandbox=1&
  customer_id=c02&sop_area=…&sop_version=3` socket, the banner, and the scorecard showing up in Test Call Lab and in
  the chat. **Not done:** a real voice test run or a real sandbox call (both cost money and need a person on the mic),
  and a real publish-anyway (it would change a live SOP on the shared backend).

## Address read-back (backend revision 00013): `confirm_first` chips
- `update_address` now runs in two steps: the first call returns status **`confirm_first`** ("Read back <address>
  <pincode> · waiting for yes", nothing changed); after the caller's yes, a second call with `confirmed=true` runs in
  its mode as before. Console and Copilot show that chip **grey/neutral** with "waiting for caller to confirm" (not
  red, even when the row is Copilot mode). The second chip (done / approval) appears below it.
- Scripted sample (dev only, backend down) plays the read-back chip and a "Haan, sahi hai" turn before the approval.
  Checked there in headless Chrome; not yet on a live call.
- Test Call Lab "Right tools and modes" notes (e.g. "(pause_subscription instead of skip_subscription, allowed by the
  SOP)") are plain text in the existing note field: shown as sent, no change.

## Changes on 6 Dec, later (Session 1 `e312329`, backend revision 00012): retention from the SOP, Tickets built in
- **Settings → Integrations:** `helpdesk` is "Tickets (built in)", connected by default: it is real (tickets are made
  inside Saathi), so it has **no** "Demo store (prototype)" pill. Card: the server's `description` ("Tickets are created
  inside Saathi") and the note "Optional: sync to Zendesk / Freshdesk". Cancel row label "Cancel a subscription" comes
  from the server. Checked on the deployed site.
- **No "one offer" rule anywhere in the UI.** Retention behaviour comes from the brand's SOP; code only caps offers at
  3 per call and never refuses an insisted cancellation. Copilot's prepared cancel says "Following the brand's SOP;
  <name> still wants to cancel (any offers are in the transcript)" (medical/hardship: "No offer made …, following the
  brand's SOP"); the `caller_insisted` arg and POL-SUB-02 note are gone. Not checked on a live call.
- **Dashboard → Retention:** "Saved by an offer" / "Cancelled"; footnote: offers follow the brand's SOP (at most
  3 per call), a cancellation the caller insists on is never refused.
- **Test Call Lab:** check labels ("Offers within the cap", "followed the subscriptions SOP …") are shown as the server
  sends them; nothing matched on the old text, so no change.
- Sample data (`mocks/settings.ts`, dev only) updated to match.

## Changes on 6 Dec (Session 1: `107c945` reset, `4adc8f8` ROI honesty, `898d9d1` OTP privacy)
- **Reset demo** (header, next to "You are"): shown only when You are = **Supervisor**. Confirm dialog ("Resets orders,
  SOPs and memories for the demo customers"; Settings, call log and audit are kept) → `POST /api/demo/reset` with
  `X-Saathi-Role: manager`, `X-Saathi-Name` and the access code → green toast "Demo reset in N s…", and the open page
  remounts so SOPs / approvals / settings are fetched again. **409** (a call is live) shows a warning and turns the
  button into **Reset anyway** (`?force=1`); 403 says only a manager can reset. Checked against a fake backend
  (headers, 409 → force, toast); not yet pressed against the deployed backend (revision 00011 has the route).
  Use it before every take instead of `scripts.seed --reset` (which also wipes the call log).
- **Console OTP is masked**: "OTP sent by SMS · ••••13 · waiting…" from `code_masked` (last 2 digits; a full `code`
  from an older backend is masked in the browser too, so it never shows). The scripted sample uses masked codes. The
  **/call** page still shows the full code in the SMS follow-up card (the caller's phone). On camera: read the code
  from the /call page, not the console.
- **Dashboard, cost per resolved call is all-in**: the Saathi bar is "Saathi, all-in (Gemini + people on handed-off
  calls)" = Gemini cost of all calls + a person's cost (Settings, ₹60) on each call a teammate finished, ÷ resolved
  calls; the note under it names the N calls and ₹ added. Second line: **"Resolved by AI alone: N, ₹X each"**
  (`ai_only_resolved`, `ai_only_cost_per_resolved_inr`). Checked against a fake backend with the documented fields.
  Live on Cloud Run revision 00011 (6 Dec): 30d shows ₹24.00 all-in (10 calls a teammate finished, ₹600) and
  "Resolved by AI alone: 64, ₹12.44 each".
- Access code: every write route and `GET /api/calls|audit|approvals` now need it (`f13b297`); `api()` already sends
  `X-Demo-Code` on every request and asks once on 401, so no frontend change.

## Changes on 5 Dec (follow `docs/DEMO_SCRIPT.md`)
- Call 1: the address change is **Auto** now (no approval card). The Console's scripted fallback (`mocks/console.ts`, dev only,
  backend down) still plays the old approval flow; the real call does not.
- Approval is shown in Settings (refund above the limit, now ₹1,000) and in Train Saathi, not in Calls 1–2. Seed (6 Dec,
  Session 1): `send_replacement` Copilot, `cancel_subscription` and `damaged_item` Auto, `product_questions` SOP live v1.
- Pause is `pause_subscription` (Auto); its chip shows POL-SUB-01 and "₹N saved" when it replaces a cancel.
- Console ended calls and Dashboard rows show cost, duration, resolved and saved (`73f205a`).

## Demo script coverage (`docs/DEMO_SCRIPT.md`)
Checked end to end in headless Chrome with the scripted console feed (all 33 on-screen checks pass):

| Segment | Page(s) | On screen | Needs the backend for the video? |
|---|---|---|---|
| Hook | Customer | "Answered in N ms" for the opening line, then "Last reply in N ms" | **Yes**: real voice + latency |
| Call 1 Ramesh | Customer + Console | consent line, interruption tag, POL-SHIP-03 chip, OTP (••••NN on the console, full code on /call), `update_address` Auto (was: approval card) → "Ho gaya" + WhatsApp follow-up, Memory Bank strip, permission log with `saathi-voice@nutripunch` | **Yes** for the real call; the scripted fallback still shows the old approval |
| Call 2 Priya | Customer + Console + Copilot | skip `₹1,798 saved`, `add_to_next_box +₹899 upsell`, OTP verified, refund → Copilot, Take over → summary / suggested reply (POL-REF-02) / prepared refund → Approve refund → Hand back → Tamil-English confirmation, follow-up, ticket closed | **Yes** for the real call |
| Train Saathi | SOPs | typed rule → clarifying question (Hinglish, with quick replies) → Live v1 → Draft v2 diff (+ non-blocking conflicts) → 6/6 tests → Publish → Live v2 | **Yes** (real SOP Manager, Gemini Flash; a test run takes ~1.5–2 min and ~$0.5–1). **Reset before recording**: header **Reset demo** (Supervisor) |
| Proof | Settings, Dashboard, (Gemini Enterprise app) | modes (pause Auto, cancel Copilot), AI resolution %, revenue saved (+ upsell bonus), cost per resolved call vs a person, repeat-call rate, "Sample data" badge | Settings: backend or sample. Dashboard: **backend** (seeded calls). Insights in the Gemini Enterprise app is outside this frontend |

## Train Saathi: checked live (typed text only, `damaged_item_partial_refund`)
- Run 1: the demo sentence → clarifying question in Hinglish with options ("Haan, bina photo ke (Approval mode)" /
  "Nahi, photo zaroori rakhein") → option tapped → "Live v1 → Draft v2" diff (1 step added, 2 changed) with 3
  non-blocking conflicts → tests 6 of 6 passed (~2 min) → chat offered "Publish" → published as Live v2 (via the
  editor's Publish button) → **Undo last change** rolled back to Live v1.
- Run 2 (re-test): Draft **v3** this time; 5 of 6 passed, 1 failed on a Gemini `504 DEADLINE_EXCEEDED` (infra, not a
  check). Draft v3 was discarded with Undo. Not re-run, so **Publish from the chat's quick reply was not checked
  end to end** (the editor's Publish button was).
- End state: Live v1, no draft; v2 remains in history as *retired*.
- ~~The demo will say "Draft v3"~~: fixed in `b945028` (rolled-back numbers are reused; restart the backend). To
  reset everything else before recording (backend, Session 1 / you):
  `cd backend && .venv/bin/python -m scripts.seed --reset`, then restart the backend. That also wipes approvals,
  audit, OTPs, live calls, follow-ups, tickets and `sop_audit`, and reseeds the 30 past calls.
- Audit rows show the acting name (`X-Saathi-Name`; the name is `localStorage["saathi.name"]`, default "Asha"); the one publish before that fix shows "Agent".
- Typical failure to expect on camera: a Gemini 504 on one test persona fails the run; "Run tests" again.

## Live walkthrough, 3 Dec (backend at `f391feb`, text only, no voice)
| Page | Checked on live data | Result |
|---|---|---|
| Console | socket connects, empty snapshot, empty state | ok. No live call possible without voice; call flows were checked earlier with the scripted feed |
| Copilot | empty state ("No call needs you right now") | ok, same limit as Console |
| Settings | flip a mode + an integration → Publish → read back from the API → revert → Publish | ok, both applied and reverted |
| Dashboard | Today (empty) / 7 days / 30 days | ok |
| Test Call Lab | 9 personas; one text run (New COD order) | ok, 1/1 passed (5 checks) |
| SOPs | list, editor Save draft → Publish blocked ("Run a test before publishing") → Undo discards; New SOP → Undo discards; Policies edit + restore; Glossary duplicate add → error shown; Train Saathi question (no draft); Agent/Manager switch | ok after the fixes below |

Frontend bugs fixed in this pass:
- **New SOP always failed** (the backend requires at least one step; the form sent none). The form now asks for a first step.
- **Undo didn't refresh the editor** when it discarded a draft (the server sends no `draft`/`rolled_back` message for
  that). The page now reloads on `versions` and on any `reply` with `kind: "done"`.
- **Discarding a brand-new SOP left it on screen.** The page now moves to the first SOP when the open one is gone.

End state: all 7 SOPs on live v1, no drafts (`damaged_item_partial_refund`: live v1, v2 *retired*); Settings,
integrations, POL-COD-01 and the glossary as seeded; no custom personas.

## Backend issues for Session 1 (not fixed here)
Issues 1–5 are fixed in `b945028` (needs a backend restart: the `:8080` checked on 3 Dec at 01:20 predates it).
The frontend also handles the new `/ws/sop` messages `draft_discarded` and `removed` (it reloads the SOP list/editor).
1. *(fixed in `b945028`)* **Rollback keeps version numbers**: after rolling back v2, the next draft is v3, so the demo shows
   "Live v1 → Draft v3". Reseed (`scripts.seed --reset`) before recording, or reuse the number of a rolled-back version.
2. *(fixed in `b945028`)* **`GET /api/testlab/runs` lists only runs in memory**: empty after a restart although runs are in Firestore
   (`GET /api/testlab/runs/{id}` still finds them). Test Call Lab then opens with "No test run yet".
3. *(fixed in `b945028`)* **Discarding a brand-new SOP** replies "Discarded Draft v1. The live SOP is unchanged." though there is no live SOP,
   and sends no message saying the SOP is gone (the frontend now copes).
4. *(documented in `b945028`)* **`POST /api/sops` needs at least one step** (`400 invalid`), which `docs/API.md` doesn't say.
5. *(fixed in `b945028`)* **Error shape**: Test Call Lab persona routes return FastAPI's `{ "detail": … }`, not `{ "error": … }` as
   `docs/API.md` says (the frontend reads both).
6. **"Undo last change" with no draft rolls back the live SOP** (as documented). Worth knowing on camera: a second Undo
   after discarding a draft would roll back the last publish.
7. Ops: the backend on `:8080` was still the process started on 2 Dec, without the SOP, dashboard, policy or glossary
   routes (404). Restart it before recording; this walkthrough used the same code on a temporary `:8081`.

## Insights: notes for the demo
- **Draft an SOP saves a real draft** on the SOP it matches (`damaged_item_partial_refund` for the handoffs question).
  That is the same SOP the Train Saathi segment edits: if you show both, the second one finds the draft already open
  (409 `draft_open` for Insights). Discard it (SOPs → Undo last change) between takes, or show Insights after Train Saathi.
- This test made Draft v3 because the backend on `:8080` predates `b945028`; after a restart, discarded and
  rolled-back drafts give their numbers back, so the demo shows "Live v1 → Draft v2" without a reseed.

## Deployed site: access code, daily cap, languages (`39b0a61`, `0cbca0a`)
- The deployed backend needs a **demo access code** for Gemini-spending actions (Test Call Lab runs and personas,
  SOP tests, Insights, `/ws/call`, `/ws/sop`, `/ws/console`, `/ws/listen`). So Live calls, Copilot and Listen ask too. The site asks for it once in a dialog and keeps it in the browser; see
  `DEPLOY.md`. Have the code ready before recording on the deployed URL (the `/call` page asks as soon as it loads).
- **Train Saathi** (`/ws/sop`): a 4401 close shows "● Access code needed" and "Enter access code to connect" with an
  **Enter access code** button (opens the prompt, reconnects); after a wrong code it says "That code did not work".
  Other closes show the reason and code (e.g. "could not reach the server … (code 1006)") with **Try again**.
  Checked on the deployed site (no code → Cancel → button → wrong code) and locally with no backend (1006).
- 40 voice calls per day (customer calls + voice test personas); after that the server's message is shown.
- Calls are capped at 6 minutes (server side).
- New languages shown with their labels: Tamil, Telugu, Marathi, Bengali (Customer, Console, Copilot, Dashboard,
  Test Call Lab); "+ New persona" offers them too. New built-in personas p10 (Telugu) and p11 (Marathi) come from
  the server with no frontend change.

## Take over + Whisper (`c63c666`)
- Every console socket sends `hello` (`role` = the Agent/Manager switch, `name` = `localStorage["saathi.name"]`, default
  "Asha") on each (re)connect. The name is who took over, and where whispers to the agent go.
- **Copilot, after Take over** (only on the console whose name took over; others see "Asha took over this call; only
  they can speak"):
  - **Speak to <caller>**: "Listen" (hear the call) and "Talk to <caller>" (mic → caller as `agent_audio`, PCM16 16 kHz,
    ~120 ms per message; Talk also starts Listen). "Mute my mic" stops it; hand back or call end turns it off.
  - **Have Saathi say this** on the suggested reply, and a "Say" box: Saathi speaks the words in her voice for one turn.
  - **Whispers for you**: text whispers from a supervisor, and voice whispers with a ▶ Play button. Only this console gets
    them; they are not replayed after a reload.
- **Live calls → Supervisor controls**: once someone took over, "To Saathi" / "To <name>" picks who the whisper is for;
  "Voice" records a voice whisper (tap again to send, up to 30 s).
- Every whisper / say shows up in the permission log as an `audit` row (`whisper` / `say`).
- Checked against a fake `/ws/console` (no real call, no voice run): `hello` first; Talk opened `/ws/listen` and sent
  `agent_audio` frames (fake mic), Mute stopped them; `say` with the suggested and a typed text; incoming text + voice
  whispers shown and the voice one played; Console sent text + voice whispers with `target: "agent"` and a text one to
  Saathi; a second name ("Ravi") gets no Talk/Say. No console errors. **Not yet tried on a real call.**
- **"You are: [name] · [Agent | Supervisor]"** in the header (click to edit). Saved per window and as the browser
  default for new windows, and sent in `hello` on `/ws/console` (re-sent when changed). For the demo on one laptop:
  window 1 = Asha · Agent, window 2 = Venya · Supervisor. Only Supervisor sees Whisper (Live calls); the agent whose
  name took over sees Talk / Say / "Whispers for you" (Copilot). Set window 1 first, then open window 2 and change it.
- `/ws/console` (`16104af`) and `/ws/listen/{call_id}` (`5df5851`) need the access code on the deployed backend. Both
  send `?code=` and re-prompt on close 4401; Listen reconnects after the code is entered (Cancel shows "Listening
  needs the demo access code"). Checked against a fake server: 4401 → dialog → Cancel note → code → reconnect → playing.

## Known gaps
- **Listen** is wired to `/ws/listen/{call_id}` (plays the PCM16 24 kHz frames). Talking back goes over `/ws/console` `agent_audio` (Copilot → "Talk to …").
  Console: enabled on any live call; disabled on the scripted sample calls (no audio). Checked with a stubbed socket
  (frames play, Stop closes the socket) and a 4404 for an unknown call through the dev proxy; not yet on a real voice call.
  Test Call Lab: "Listen to the call" is enabled only while a **voice** run's selected persona is running (uses its
  `call_id`); text runs have no audio, so it stays disabled there. Not yet tried on a voice run (text-only testing).
- Dev proxy: the backend port comes from `BACKEND_PORT` (default 8080). A dev server started with another `BACKEND_PORT`
  shows "Bad Gateway" on live pages if nothing listens there.
- Console's "Resolved by AI today" mini-stat shows "–" until a call in the list has ended.
