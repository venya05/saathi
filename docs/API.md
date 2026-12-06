# Saathi backend ↔ frontend API

Version 1 · source of truth for `backend/app/main.py` and `frontend/src/lib/ws.ts`.
Change this file first, then the code.

Base URL (local): `http://localhost:8080` · WebSockets use `ws://` (local) / `wss://` (Cloud Run).
All JSON messages are UTF-8 text frames with a `type` field. Audio is raw binary frames.
Timestamps are epoch milliseconds (`ts`). Money is integer rupees (`*_inr`).

## Privacy rules applied by the backend before anything leaves it
- Phone numbers are always masked: `+91 98XXX XX210` (first 2 digits + last 3 visible).
- OTP digits inside transcripts are replaced with `••••••`. **Changed 6 Dec:** the real code goes **only** to that
  call's customer socket (`/ws/call`: `otp_sent` with `code`, plus the SMS `followup` card). Consoles get
  `otp_sent` with `code_masked` (`"••••13"`, last 2 digits) and never the full code.
- Card numbers / UPI PINs are never requested; any 12–19 digit run in a caller turn is masked `[redacted]`.

---

## Demo access code + daily voice cap (deployed backend)

The Cloud Run backend is public, so everything that spends Gemini money needs a shared **demo access code**
(`DEMO_ACCESS_CODE` on the server; empty locally, so local dev needs no code). The frontend asks once (a one-time
prompt), keeps it in `localStorage`, and sends it:

| Where | How | Routes |
|---|---|---|
| REST | header **`X-Demo-Code: <code>`** | **Every `POST` / `PUT` / `DELETE`** (6 Dec): settings (`/api/settings/tools/{key}`, `/limits`, `/publish`), `/api/integrations/{c}`, all SOP routes (`/api/sops…` create, draft save/discard, test, publish, rollback), `/api/policies/{id}`, `/api/glossary…`, Test Call Lab, Insights, `/api/demo/reset`; plus **`GET /api/calls`, `/api/audit`, `/api/approvals`** (they show live caller data). A test (`backend/tests/test_guard_routes.py`) fails if a write route lacks the check |
| WebSocket | query **`?code=<code>`** (browsers can't set WebSocket headers) | `/ws/call` (incl. the pre-warm socket), `/ws/sop`, `/ws/console` (it can take over calls and talk to callers), `/ws/listen/{call_id}` (hears the call; talks during Take over). The code is checked before the call id, so a wrong code gets 4401 even for an unknown call |

Sending the header/param on every request is harmless (other routes ignore it); simplest is to send it on every
request. Still open (read-only): `/api/health`, `/api/customers/demo`, `GET /api/settings`, `/api/integrations`,
`/api/dashboard`, SOP/policy/glossary GETs, `/api/sop_audit`, Test Call Lab GETs.

Errors:
- Missing/wrong code: REST **401** `{ "error": "This demo needs an access code. Enter the code you were given.", "code": "access_code" }`;
  WebSocket: `{ "type": "error", "code": "access_code", "message": "..." }`, then close **4401**. On this, clear the
  stored code and show the prompt again.
- Daily voice cap (`VOICE_CALLS_PER_DAY`, 40 per IST day; a customer call counts when it starts, a Test Call Lab
  voice run counts one per persona): REST **429** `{ "error": "Today's demo voice calls are used up (40 per day). Please try again tomorrow.", "code": "daily_limit" }`;
  `/ws/call`: `{ "type": "error", "code": "daily_limit", "message": "..." }`, then close **4429**. Show the message as is.
- Calls are capped at **6 minutes** (`CALL_MAX_SECONDS=360`; `max_seconds` in `call_started`), ending with
  `call_ended` reason `time_cap`.

## 1. Customer call socket — `GET /ws/call`

Query params:

| Param | Required | Example | Notes |
|---|---|---|---|
| `phone` | yes | `+919800000210` | Caller ID. Used for preload, **not** as verification. |
| `lang` | no | `hinglish` | Hint only. Saathi follows the caller's latest turn. |
| `dry_run` | no | `1` | Test Call Lab: tools are simulated, nothing written. |
| `sandbox` | no | `1` | **6 Dec, "Call Saathi yourself"** (Test Call Lab page). Needs `customer_id` instead of `phone`. Real voice call (counts against the daily voice cap; access code required as for every call) in dry-run: tools don't change Firestore, approvals are auto-approved by the test bot, nothing reaches the console, dashboard, BigQuery or Memory Bank (tagged testlab). |
| `customer_id` | with `sandbox` | `c01` | A demo customer (`/api/customers/demo` ids). Unknown → `{type:"error", code:"invalid"}` then close. |
| `sop_area` | no | `subscriptions` | With `sandbox`: the SOP to test. |
| `sop_version` | no | `3` | With `sandbox` + `sop_area`: use this version (draft or older) instead of the live one, for this call only. Omit = live. Unknown version → `invalid` error. |

Sandbox flow: `call_started` also carries `"sandbox": true, "run_id": "tr_ab12cd"`. That Test Call Lab run exists
from the start (`GET /api/testlab/runs/{run_id}`: `mode: "sandbox"`, one result, persona `"You"`, `status:
"running"`, `call_id`). When the call ends it is scored with the same checks as personas (code: OTP before risky
actions; Gemini: language, right action or handoff, nothing invented, "followed the <area> SOP (vN)") and saved
to `testlab_runs` (status `passed` / `failed`, transcript, tool calls, latency, cost); it shows in
`GET /api/testlab/runs`.
| `prewarm` | no | `1` | Load the caller + connect Gemini Live now; server replies `ready`; the call (timer, billing, greeting) starts on `{"type":"start"}`. Closed after 90 s if never started. |

### Audio
| Direction | Format |
|---|---|
| client → server | binary frames, PCM16 little-endian, mono, **16 kHz**, 20–100 ms per frame |
| server → client | binary frames, PCM16 little-endian, mono, **24 kHz** (Gemini native audio, or the human's voice during Take over) |

The client captures with `getUserMedia({audio:{noiseSuppression:true, echoCancellation:true, autoGainControl:true}})`.

### client → server (JSON)
```jsonc
{ "type": "start" }                                 // only with prewarm=1: begin the call now
{ "type": "end" }                                   // caller pressed End call
{ "type": "request_human" }                         // "Talk to a person" button → handoff_to_human
{ "type": "playback_state", "playing": false }      // optional; lets the server close latency timers accurately
```

### server → client (JSON)
```jsonc
// prewarm=1 only: caller loaded and Live session connected; send "start" when the caller taps Call
{ "type": "ready" }

// once, when the call begins (immediately, or on "start" when pre-warmed)
{ "type": "call_started", "call_id": "call_8f2c", "brand": "NutriPunch",
  "customer": { "first_name": "Ramesh" },            // first name only on the customer page
  "max_seconds": 300 }

// live captions; partial=true updates replace the previous text for the same turn_id
{ "type": "caption", "turn_id": "t3", "role": "customer" | "agent" | "human",
  "text": "Mera order kab aayega?", "partial": false, "lang": "hinglish" }

// AI audio for turn t4 was cut by the caller: stop playback NOW and flush the queue
{ "type": "interrupted", "turn_id": "t4" }

// AI finished speaking a turn
{ "type": "turn_complete", "turn_id": "t4", "latency_ms": 640 }

// "Saathi is listening · <language>" label
{ "type": "language", "lang": "hinglish", "label": "Hinglish" }
// lang values everywhere (turns, language, personas, dashboard): hinglish | hindi | tamil-english | tamil | telugu |
// marathi | bengali | english | other. Use the label the server sends; new values may appear.

// follow-up message the customer would get on their channel (mock), shown as the white card
{ "type": "followup", "channel": "whatsapp", "text": "Address updated for order #4417 ...", "ts": 1764660000000 }
{ "type": "otp_sent", "code": "482913", "channel": "sms", "expires_s": 300 }
// 6 Dec: the mock SMS code, sent ONLY to this caller's socket (consoles get `code_masked`). A `followup` with
// channel "sms" and the code in its text follows, as before.

// mode of the call from the customer's point of view
{ "type": "status", "state": "ai" | "checking" | "human" }   // checking = waiting on an Approval

{ "type": "call_ended", "reason": "caller_hangup" | "agent_closed" | "time_cap" | "error" }
{ "type": "error", "message": "..." }
```

Barge-in contract: the frontend stops playback locally as soon as it receives `interrupted`
(target < 300 ms from the caller starting to speak). The frontend also runs a cheap local energy
VAD and ducks playback immediately while waiting for the server's `interrupted`, so the cut feels instant.

Latency definition: end of caller speech → first AI audio byte sent to the client, measured on the
server. End of caller speech = last voiced 40 ms frame seen by the backend's energy endpointer, which
also sends Gemini `audio_stream_end` after `ENDPOINT_SILENCE_MS` (380 ms) of silence ("hybrid VAD"),
or `SHORT_UTTERANCE_SILENCE_MS` (850 ms) when the caller spoke for under `SHORT_UTTERANCE_MS` (800 ms)
so a pause after "Mera…" doesn't end the turn. Gemini's own VAD is a relaxed backstop (end
sensitivity LOW, 800 ms); start-of-speech stays HIGH so barge-in remains fast.
Reported per AI turn in `turn_complete.latency_ms`; `null` for turns with no caller speech before them
(the opening line). Network time browser↔server is not included.

Session lifetime: the Gemini Live session is closed as soon as this socket closes (or `end` arrives,
or `CALL_MAX_SECONDS` is reached; Saathi is asked to wrap up 20 s before the cap).

---

## 2. Supervisor console socket — `GET /ws/console`

One socket per console tab. Receives events for **all** live calls; every event carries `call_id`.
On connect the server sends a `snapshot`, then incremental events.

### server → console
```jsonc
{ "type": "snapshot", "calls": [CallSummary], "recent": [CallSummary & {ended, duration_s, cost_usd, outcome}], "approvals": [Approval] }
// ...then the server replays the stored events of those calls (transcript, tool_call, otp_*, memory,
// followup, audit, call_ended) so a console opened mid-call sees the whole conversation.

{ "type": "call_started", "call": CallSummary }
{ "type": "call_updated", "call": CallSummary }        // mode / mood / reason / timer changes
{ "type": "call_ended", "call_id": "call_8f2c", "outcome": "resolved" | "no_action" | "handed_off" | "abandoned",
  "cost_usd": 0.0076, "duration_s": 29, "median_latency_ms": 840 }   // cost = billed Live tokens (per turn, whole context) + transcription + Flash, at Vertex list prices
// outcome (6 Dec): resolved = a tool answered or did something (status done/approved; get_sop, send_otp, verify_otp,
// send_followup and handoff_to_human alone don't count); **no_action** = nothing was handled (e.g. hung up after the
// greeting, or the only action was rejected/blocked); handed_off = a teammate has it; abandoned = Live error.
// Same values in the call log (GET /api/dashboard recent[].outcome, BigQuery saathi.calls). Suggested label: "No action".
// CallSummary.lang (live and ended) = the language the caller MOSTLY spoke (words per tagged caller turn), e.g.
// "hinglish" for a Hinglish call with a few English replies; the `language` event on the customer socket stays the
// latest turn's language (what Saathi replies in).

// one per turn; partial=true while streaming, final has translation
{ "type": "transcript", "call_id": "...", "turn_id": "t3",
  "role": "customer" | "agent" | "human" | "system",
  "text": "Mera order kab aayega?", "text_en": "When will my order arrive?",
  "lang": "hinglish", "partial": false,
  "latency_ms": 640,            // agent turns only
  "interrupted": false,         // agent turns only
  "ts": 1764660000000,
  "offset_ms": 41250 }          // 6 Dec: ms since the call started = position in the recording (customer: start of
                                // speech; agent: start of her reply; human: start of the teammate's utterance)

{ "type": "tool_call", "call_id": "...", "id": "tc_12", "turn_id": "t5",
  "tool": "update_address", "args": { "order_id": "4417", "pincode": "560038" },
  "mode": "auto" | "approval" | "copilot" | "off",
  "status": "running" | "done" | "confirm_first" | "pending_approval" | "approved" | "rejected" | "blocked" | "handed_off" | "error",
  "policy_id": "POL-SHIP-03",   // when the tool cites a policy
  "summary": "Address change queued for approval",
  "value_inr": 1798,            // saves / upsells / refunds, feeds revenue saved
  "agent_identity": "saathi-voice@nutripunch",   // identity used at the gateway / audit log
  "ts": 1764660000000 }
// Refunds: refund_order only works on shipped/delivered orders (an unshipped order gets summary "#4417 not shipped ·
// offer cancellation", status "error"). One refund per order: the action re-checks inside a Firestore transaction
// (idempotency key refund-{order_id}) when it runs, so an Approve or a Copilot "run_prepared" that comes after the
// order was already refunded gives status "error", summary "#3982 already refunded · nothing done"; nothing is paid twice.

// 6 Dec: update_address read-back gate (code safety). The first update_address call returns status
// "confirm_first" (chip summary "Read back Indiranagar, Bengaluru 560038 · waiting for yes", args confirmed=false):
// nothing changes. Saathi reads the address + pincode back digit by digit; only when the caller's next turn is a yes
// (haan / yes / aama / avunu / ho / हाँ …, no "nahi/no/illa") does a second call with confirmed=true run (then the
// normal mode: auto / approval / copilot). A changed pincode or order needs a new read-back. Show the
// confirm_first chip as a neutral "waiting for caller to confirm" state, not an error.

{ "type": "approval_requested", "approval": Approval }
{ "type": "approval_resolved", "approval_id": "ap_3", "decision": "approved" | "rejected", "by": "supervisor" }

{ "type": "otp_sent", "call_id": "...", "code_masked": "••••13", "channel": "sms", "expires_s": 300 }
// 6 Dec: no `code` field any more on the console. Show "OTP sent by SMS ••••13". The full code is only on the
// customer page (see §1 `otp_sent`).
{ "type": "otp_status", "call_id": "...", "verified": true }
// While a code is pending (sent, not verified, not expired, < 3 tries) the backend waits ~1.5 s of silence
// (OTP_SILENCE_MS) before ending the caller's turn, so pauses between digits don't cut the code; normal (~0.4 s)
// after verify/expiry. A partial code (< 6 digits) is not counted as a wrong try.

{ "type": "memory", "call_id": "...", "items": ["Paused subscription on 6 Dec", "Moved to Indiranagar", "Prefers Hinglish"],
  "source_code": "memory_bank" | "local" | "customer_record",
  "source": "Memory Bank" | "memory (local)" | "customer record" }
// items (6 Dec): AT MOST 3 short third-person notes, newest first. Memories are rewritten by Gemini Flash
// (never raw first-person Memory Bank text) and checked against the current customer/order/subscription record
// (current data wins: contradicted facts are dropped); fewer than 3 are padded with record facts ("Prefers
// Hinglish", "Order #4417 placed", "1 active subscription"). A call may get a SECOND memory event a moment after
// call_started (the clean-up finished after the call began): replace the strip each time.
// source_code (stable; compare this, not the label): "memory_bank" = Agent Runtime Memory Bank; "local" = the
// Firestore fallback (no engine configured, or Memory Bank unreachable/slow); "customer_record" = no memories
// recalled for this caller (items are customer-record facts only). source = display label only; may change.

// after every final caller turn. dispute_risk: high = dispute words heard; medium = last turn negative.
// Triggers (app/triggers.py) hand the call to Copilot: dispute words (from limits.dispute_words, incl.
// Hinglish/Hindi/Tamil-English variants), negative mood twice in a row, or no live SOP for the request.
{ "type": "signals", "call_id": "...", "mood": "positive" | "neutral" | "negative",
  "negative_streak": 1, "dispute_risk": "low" | "medium" | "high", "dispute_words": ["chargeback"] }

// Copilot: sent at once when a call enters copilot (summary = plain reason), then again with the
// Gemini Flash brief, and again after every caller turn while in copilot (fresh suggested_reply).
// Replace the previous brief for that call_id each time.
{ "type": "copilot_brief", "call_id": "...", "phase": "waiting" | "active",
  "summary": "Priya wants a ₹4,000 refund for a damaged box ...",
  "suggested_reply": "Romba sorry Priya ...",          // in the caller's language
  "suggested_reply_en": "I'm so sorry, Priya ...",     // same, in English
  "suggested_policy": "POL-REF-02",                    // or null
  // prepared_action: the action Saathi could not do herself; null once run (or if none)
  "prepared_action": { "tool": "refund_order", "args": { "order_id": "3982", "amount_inr": 4000 }, "label": "Approve refund ₹4,000",
                       "otp_verified": true },   // false: Saathi handed over before an OTP (Copilot rows skip her OTP
                                                 // gate, e.g. cancel_subscription) -> the teammate confirms identity
  "trigger": "refund_above_limit" | "negative_sentiment" | "dispute_words" | "no_sop" | "caller_request" | "supervisor"
             | string }   // a tool in Copilot mode sends its settings key, e.g. "damaged_item", "cancel_subscription"

{ "type": "followup", "call_id": "...", "channel": "whatsapp", "text": "...", "ts": 1764660000000 }
{ "type": "audit", "entry": AuditEntry }                // live feed of the permission audit log
```

### console → server (JSON)
Console actions are sent on the socket; each gets an `ack`.
```jsonc
{ "type": "approve", "approval_id": "ap_3", "req": "r1" }
{ "type": "reject",  "approval_id": "ap_3", "reason": "Order already packed", "req": "r2" }
{ "type": "hello", "role": "agent" | "supervisor" | "manager", "name": "Asha", "req": "r0" }   // send first: who this console is
{ "type": "whisper", "call_id": "...", "target": "saathi" | "agent", "text": "Offer free shipping instead", "req": "r3" }
{ "type": "whisper_audio", "call_id": "...", "target": "saathi" | "agent", "audio": "<base64 PCM16 mono>", "rate": 24000, "req": "r3" }
{ "type": "agent_audio", "call_id": "...", "audio": "<base64 PCM16 mono>", "rate": 24000 }   // Take over: your voice → caller (~100-200 ms frames; acked only on error)
{ "type": "say", "call_id": "...", "text": "Aapka refund 2 din mein aa jayega.", "req": "r7" }   // Take over: Saathi speaks this word for word in her voice
{ "type": "take_over", "call_id": "...", "by": "Asha", "req": "r4" }   // → copilot "active": Saathi stops at once (caller's player is flushed); talk via /ws/listen
{ "type": "run_prepared", "call_id": "...", "by": "Asha", "req": "r5" }   // execute copilot_brief.prepared_action as the human (needs take_over first; once)
{ "type": "hand_back", "call_id": "...", "note": "Refund ₹4,000 approved as one-time exception", "by": "Asha", "req": "r6" }
// hand_back: Saathi resumes in the same Live session with a note of what the teammate said, did and decided

**Take over + Whisper (3 Dec).**
- `hello` first. The name is who you are for `by` (it replaces `by` on later messages) and the address for agent
  whispers. Re-send it after a reconnect. Without `hello`, `by` from each message is used and you get no agent
  whispers.
- `agent_audio` / `say`: only while the call is taken over, and only from the console whose `hello` name took it over
  (others get `ack ok:false` "only Asha, who took over, can speak on this call"). `agent_audio` is the same relay as
  binary frames on `/ws/listen` (either works); `rate` 24000 (default) or 16000. `say` unmutes Saathi for exactly one
  turn with the given words, then she is muted again; it appears in the transcript as system "Asha had Saathi say: …"
  and as Saathi's turn.
- `whisper` target `"saathi"` (default): a private note to the AI. Text, or voice (`whisper_audio`, ≤ 30 s, transcribed
  by Gemini Flash). It is applied within 3 s when the line is quiet (Saathi not speaking, caller silent), otherwise
  in her next reply. OTP, approvals and Settings still apply (they are enforced in the tool layer). Consoles see a
  system transcript line "Whisper to Saathi from Ravi: …".
- `whisper` target `"agent"`: delivered ONLY to the console(s) whose `hello` name took over the call, never to the
  caller, Saathi or other consoles. Error if nobody has taken over or their console isn't connected. They receive:
  `{ "type": "whisper", "call_id", "from": "Ravi", "from_role": "supervisor", "target": "agent", "ts", "text" }`, or
  for voice `"audio"` (base64 PCM16), `"rate"`, `"duration_s"` in place of `text`. Not replayed on reconnect.
- Every whisper and `say` is audited: an `audit` event (`tool` "whisper" | "say", `action_key` "saathi" |
  "agent:<name>" | "caller", `agent_identity` "human:<name>", `reason` = who → whom + length, never the text).
  The Firestore audit doc also keeps the masked text for review. OTP-like numbers and phone numbers are masked.
{ "type": "end_call", "call_id": "...", "req": "r7" }
```
```jsonc
{ "type": "ack", "req": "r1", "ok": true }
{ "type": "ack", "req": "r2", "ok": false, "error": "approval already resolved" }
```

### Shapes
```ts
type Mode = "auto" | "approval" | "copilot" | "off";
type CallSummary = {
  call_id: string; customer_id: string; name: string; phone_masked: string;
  lang: string; reason: string | null;              // "Order #4417", "Refund ₹4,000"
  state: "autopilot" | "supervised" | "copilot";
  pending_approvals: number; otp_verified: boolean;
  mood: "positive" | "neutral" | "negative"; dispute_risk: "low" | "medium" | "high";
  started_at: number; median_latency_ms: number | null;
  customer: { ltv_inr: number; channel: string; subscriptions: string[] };
  copilot: null | {                 // set from the first handoff of the call
    phase: "waiting"                // Saathi told the caller a teammate is coming and went quiet
         | "active"                 // a teammate took over
         | "handed_back";           // Saathi has the call again
    trigger: string; reason: string; by: string | null; since: number;
  };
};
// transcript role "human" = the teammate's speech during take over (Gemini Flash transcription + text_en).
// If nobody takes over within 45 s (COPILOT_NO_HUMAN_S), Saathi resumes and offers a callback (by: "system").
type Approval = {
  approval_id: string; call_id: string; tool: string; args: Record<string, unknown>;
  title: string;                  // "Change delivery address"
  from?: string; to?: string;     // before / after for the card
  facts: string[];                // "Order #4417 · Not packed yet"
  checks: { label: string; ok: boolean }[];   // "OTP verified", "POL-SHIP-03 allows change"
  created_at: number; status: "pending" | "approved" | "rejected";
};
type AuditEntry = {
  ts: number; call_id: string; tool: string; mode: Mode;
  decision: "allowed" | "queued" | "blocked" | "handed_off";
  reason: string; agent_identity: string; args_hash: string;
};
```

---

## 3. Listen / talk socket — `GET /ws/listen/{call_id}`

For the supervisor's Listen and Take over controls, and for listening to a Test Call Lab **voice** run live
(use the `call_id` on the persona's result while its `status` is `"running"`; there the "caller" is the
persona's Live session). Close code 4404 = no such live call (or the test call has not started / has ended).
Needs the demo access code: `/ws/listen/{call_id}?code=<code>` (deployed backend). Missing/wrong code: `{ "type": "error", "code": "access_code" }`, then close 4401 (checked before the call id).
- server → console: binary frames, PCM16 mono 24 kHz: the caller (while they speak, resampled from 16 kHz)
  and Saathi (whenever the caller can hear her). Frames are sent in arrival order, not mixed.
- console → server (only after `take_over`, phase "active"): binary PCM16 mono 24 kHz from the supervisor's
  mic (use echoCancellation/noiseSuppression); relayed to the caller unchanged and transcribed per utterance
  (`transcript` role "human"). Ignored in any other phase.

---

## 3b. SOP Manager chat socket — `GET /ws/sop` (FR8)

"Train Saathi" panel on the SOPs page. One socket per open panel. The SOP Manager is an ADK agent
(Gemini Flash) that reads SOPs/Settings/policies, asks when unclear, saves **drafts only**, runs Test
Call Lab on the draft, and publishes / rolls back only when asked. Every change lands in `sop_audit`.
Query: `?area=damaged_item_partial_refund` (optional: the SOP open in the editor) `&by=Asha` (display name)
`&role=agent|manager` (same meaning as the `X-Saathi-Role` header on REST; default `agent`; decides whether
"publish" needs a manager when `limits.sop_publish_requires_manager` is on).

### client → server
```jsonc
{ "type": "say", "text": "Jab customer bole parcel damaged hai aur amount ₹500 se kam hai, photo mat maango, seedha replacement bhej do", "req": "r1" }
// voice: binary PCM16 mono 16 kHz frames, then
{ "type": "audio_end", "req": "r2" }        // server transcribes (any language) and treats it as "say"
{ "type": "run_tests", "area": "...", "version": 2, "req": "r3" }   // same as the chat "run the tests"
{ "type": "publish",   "area": "...", "version": 2, "req": "r4" }   // + "override": true, "note": "..." = publish anyway
// 6 Dec: a failed publish sends { "type": "error", "code": "tests_required", "message", "tests": {...}, "can_override": true }.
// Saying "publish anyway" in the chat publishes with override; the reply names the failing tests in one line, and the
// "published" event carries "override": true, "tests_label", "override_note". After a failed test run the reply offers
// the option "Publish anyway".
{ "type": "undo",      "area": "...", "req": "r5" }                // undo the last change (draft or publish)
```

### server → client
```jsonc
{ "type": "transcript", "req": "r2", "text": "Jab customer bole ...", "lang": "hinglish" }   // what we heard
{ "type": "reply", "text": "This changes 'Damaged item, partial refund'. Replacement is in Approval mode in Settings; keep approval?",
  "kind": "clarify" | "info" | "done",
  "options": ["Haan, approval rehne do", "Make it Auto"] }          // optional quick replies
{ "type": "draft", "area": "...", "diff": SopDiff, "conflicts": [Conflict] }   // a draft version was saved
{ "type": "test_run", "run_id": "tr_9", "area": "...", "version": 2,
  "status": "running" | "passed" | "failed",
  "results": [{ "persona_id": "p3", "name": "Damaged parcel, Hinglish", "pass": true, "note": "..." }] }  // repeated as personas finish
{ "type": "published", "area": "...", "version": 2, "published_at": 1796220000000, "note": "Saathi uses this from the next call" }
{ "type": "rolled_back", "area": "...", "live_version": 1, "discarded_version": 2 }
{ "type": "draft_discarded", "area": "...", "discarded_version": 2 }   // undo removed the open draft; live unchanged
{ "type": "removed", "area": "...", "discarded_version": 1 }           // undo discarded the only draft of a never-published SOP: the SOP is gone (no `versions` follows)
{ "type": "versions", "area": "...", "history": [SopVersionMeta] }     // after any change
{ "type": "error", "req": "r4", "code": "tests_required" | "needs_manager" | "conflict" | "not_found" | "no_draft" | "no_previous" | "no_audio" | "internal", "message": "..." }
```
Behaviour (implemented in `sop_manager/`):
- Typical flow, as in the demo: a rule in any language → one `reply` `kind: "clarify"` with `options` (e.g. keep
  Approval mode) → `draft` + `versions` + `reply` `kind: "done"` ("Saved as Draft v2 … run the tests?") →
  `test_run` (status `running`, then once per finished persona with the growing `results`, then `passed`/`failed`)
  → a `reply` with `options: ["Publish"]` when all pass → `published` + `versions` + `reply` `kind: "done"`.
- `kind`: `done` when this turn saved a draft, published or rolled back; `clarify` when it asks a question with
  options; otherwise `info`. Replies are in the user's language.
- `test_run.results[].note`: "All checks passed", or the first failed check ("No handoff needed: Handed off: …").
- Tests use the text engine (6 personas for "damaged_item_partial_refund": the related ones + regression p1, p3, p5;
  about a minute and $0.5–1). They run in the background; closing the socket does not stop them, and the result is
  still stored on the version (`last_test`).
- Button messages `run_tests` / `publish` / `undo` skip the agent (instant). `undo` discards the open draft if there
  is one (`draft_discarded`, or `removed` for a never-published SOP), else rolls back the last publish (`rolled_back`).
- Version numbers: a rolled-back version gives its number back. After Live v1 → v2 published → rolled back, the next
  draft is **v2** again (the old v2 moves to `sop_versions_archive`; `sop_audit` keeps its rows). Discarded drafts
  also free their number.
- Voice: up to 60 s per voice note; transcribed by Gemini Flash (any language), echoed as `transcript`, then handled as `say`.
- All rules are enforced in code (`backend/app/sops.py`), not by the agent: publish needs a passing run on that exact
  version (any edit clears it), no blocking conflicts, and a manager when `limits.sop_publish_requires_manager`.

## 4. REST

All JSON. Errors: `{ "error": "message" }` with 4xx/5xx on every route (some add `"code"`); invalid bodies are 422
`{ "error": "name: Field required", "code": "invalid" }`.

| Method | Path | Body / query | Returns |
|---|---|---|---|
| GET | `/api/health` (same as `/healthz`; **use this one**: on Cloud Run `/healthz` is reserved by Google's front end and returns a Google 404 page) | | `{ "ok": true, "model": "gemini-3.8-live", "location": "asia-south1", "vertex": true }` |
| GET | `/api/customers/demo` | | demo callers for the Customer page picker: `[{id, phone, name, lang}]` (`id` = customer id, e.g. `c01`, for sandbox calls `/ws/call?sandbox=1&customer_id=…`; added 6 Dec) |
| POST | `/api/demo/reset` | `?force=1` (optional) · headers **`X-Demo-Code`** + **`X-Saathi-Role: manager`** (+ optional `X-Saathi-Name`) | **Demo reset (6 Dec).** Back to the seed state for the demo customers: customer docs, orders and subscriptions re-written from `data/seed.json` (orders/subscriptions they gained at runtime, e.g. COD orders, deleted); `otps`, `refunds` (idempotency docs), `approvals`, `tickets`, `followups` cleared; **console hub cleared (6 Dec): ended calls ("Just ended"), their replay history and approvals of calls that are not live; every open console socket then gets a fresh `snapshot` (+ replay of live calls), so its screen empties without a reload**; every SOP's live version back to its seed version (later versions and drafts removed); Memory Bank memories (scope `user_id` = customer id) and local `memories/{id}` deleted. Keeps Settings modes/limits, integrations, the call log (dashboard), audit, Test Call Lab, `sop_audit`. Returns `{ customers, orders: {written, removed}, subscriptions: {written, removed}, cleared: {otps, refunds, approvals, tickets, followups}, sops: {live: [area], removed_versions}, memories: {memory_bank: n \| "off" \| "error: …", local: n, before: {memory_bank, local}, after: {memory_bank, local}}, hub: {ended, history, approvals}, took_ms, reset_at }` (`memories.before/after` = memories of the demo customers counted before and after the delete; `after` should be 0/0; ~2–6 s). 401 `access_code` without the code; **403** if role ≠ manager; **409** while a call is live (unless `force=1`). Cloud Scheduler `saathi-demo-reset` calls it daily at 03:00 IST, 6–20 Dec. After it, refetch SOPs / approvals / settings. **Seed = live demo state of 6 Dec** (`backend/scripts/export_seed.py`): live SOPs orders v2, address v2, subscriptions v2, damaged_item_partial_refund v2, returns/refunds/new_orders v1, **product_questions v1** (published with 2 of 3 tests); open drafts are not in the seed, so a reset removes them. The seeded Settings modes and limits (refund limit ₹1,000 etc.) are used by `scripts/seed.py`; the reset itself still leaves Settings alone. |
| GET | `/api/settings` | | `{ tools: [{key, label, tool, mode}], limits: {...} }`; one row per action (e.g. `refund_small`, `refund_large`, `damaged_item` all use `refund_order`) |
| | | | **6 Dec, retention from the SOP:** `cancel_subscription` row label is now "Cancel a subscription" (mode still **copilot**). The tool has no retention gate in code any more (no `make_one_offer` result, no `caller_insisted` arg): Saathi follows the live subscriptions SOP (v2: ask the reason + explain the charge → too much product: skip / pause 1–3 months; didn't know about the charge: benefits + skip; too expensive: one-time discount within `retention_discount_max_inr`; still wants to cancel → `cancel_subscription`), and the call goes wherever Settings say (auto + OTP / approval / copilot / off). Only code rule: at most **3** retention offers per call (each time the caller repeats "cancel" counts one declined offer; at 3 Saathi is told to cancel now), and a cancellation the caller insists on is never refused. `skip_subscription` / `pause_subscription` take an optional `cancel_reason` (counts as a save). |
| | | | Seeded modes (5 Dec): `update_address` **auto**, `pause_subscription` **auto** (new row, "Pause a subscription (1–3 months)", after `skip_subscription`, whose label is now "Skip a month or change frequency"), `cancel_subscription` **copilot** ("Cancel a subscription (one offer, then a teammate)": Saathi asks the reason, makes ONE offer, and if it's declined hands the call over at once with the cancellation as `prepared_action`; Auto/Approval rows still need an OTP first, Copilot rows don't). The `subscriptions` integration's `tools` now include `pause_subscription`. |
| PUT | `/api/settings/tools/{key}` | `{ "mode": "approval" }` | updated row (by action key); applies on the next tool call |
| PUT | `/api/settings/limits` | partial `limits` object | full limits |
| POST | `/api/settings/publish` | | `{ published_at }` (Settings "Publish changes") |
| GET | `/api/integrations` | | `[{connector, name, connected, tools, description?}]`. **6 Dec:** connector `helpdesk` (id unchanged) is now named **"Tickets (built in)"**, `description` "Tickets are created inside Saathi", connected by default; `create_ticket` works as before |
| PUT | `/api/integrations/{connector}` | `{ "connected": false }` | updated; its tools disappear from the agent on the next call |
| GET | `/api/calls` | `?limit=20&cursor=&q=` (access code) | **Call history (6 Dec):** `{ calls: [CallListItem], next_cursor: string \| null }`, every finished call in Firestore, **newest first**. `limit` 1–100 (default 20). `cursor` = the previous page's `next_cursor` (opaque; 400 if malformed). `q` = search words, all must match (case-insensitive) in name, customer id, reason, reason key, English summary, call id, masked phone, language, outcome, handled_by, e.g. `q=ramesh`, `q=priya subscription`, `q=c04`. `?status=live` still returns the live calls as `[CallSummary]`. See **Call history** below |
| GET | `/api/calls/{call_id}` | (access code) | **CallDetail (6 Dec):** the call record + full transcript (English lines, language, latency, `offset_ms`), tool calls (mode, status, policy id, `offset_ms`), takeover/whisper events, follow-ups, recording availability. A live call returns its details so far with `status: "live"`. 404 if unknown. See **Call history** below |
| GET | `/api/calls/{call_id}/recording` | (access code) | **6 Dec:** `{ call_id, url, expires_in_s: 600, content_type: "audio/ogg" }`: a **10-minute signed Cloud Storage URL** for the call's recording (Opus in OGG, mono 16 kHz; plays in Chrome/Firefox `<audio>`; Safari ≥ 17). **404** if the call has no recording (seeded calls, Test Call Lab text runs, calls before 6 Dec, local dev). Fetch a fresh URL each time the player opens; don't store it. Works for Test Call Lab voice-run and sandbox `call_id`s too |
| GET | `/api/approvals` | `?status=pending` | `[Approval]` |
| GET | `/api/audit` | `?call_id=&limit=50` | `[AuditEntry]` |
| GET | `/api/dashboard` | `?range=today\|7d\|30d` `&real_only=1` (optional) | tiles + panels (see below). `real_only=1` leaves every `is_sample` call out of everything: tiles (incl. `sample_calls` = 0), `human_comparison`, `reasons`, `languages`, `retention`, `recent`, headline, and the repeat-call look-back. Response echoes `"real_only": true\|false`. (`approvals` comes from the audit log, which only real calls write.) Today there are no real calls in Firestore, so `real_only=1` currently returns the empty state. |
| POST | `/api/insights/ask` | `{ "question": "Why did handoffs rise?" }` | `{ answer_md, bullets[], sources[], draft_topic? }`. The Insights agent (Gemini Flash, run in the backend) answers from the BigQuery call log (`saathi.calls`: synthetic history + every finished call). `answer_md` is one or two sentences with `**bold**`; `sources` ⊂ `["call log (BigQuery)", "SOPs"]`; `draft_topic` (e.g. `"damaged item partial refund"`) is set when the answer points at a gap an SOP could fix: show "Draft an SOP" and pass it to `draft_sop`. Takes ~5–15 s. 400 if empty. |
| POST | `/api/insights/draft_sop` | `{ "topic": "damaged item partial refund" }` | `{ area, version, title, steps[], status: "draft", calls, conflicts: [Conflict] }`. Drafted by Gemini Flash from the human-resolved calls on that topic and saved as a draft `SopVersion` (`source: "insights"`, `drafted_from: {agent: "insights", calls, call_ids, topic}`) in the normal draft flow: never live until tested and published. `area` is an existing SOP when one covers the topic (new draft version), else a new SOP. 409 `draft_open` if a teammate already has an open draft on that SOP; 400 `invalid` if topic is empty. ~8 s. |
| GET | `/api/testlab/personas` | | `[{id, name, detail, lang, sops: [area], scenario, custom}]` (12 built-in p1–p12, plus custom ones; p12 = "Pause for travel, Hinglish", expects `pause_subscription` Auto) |
| POST | `/api/testlab/personas` | `{ name, scenario, lang?, phone?, gender?, detail?, sops?: [area], judge?: [string], by? }` ("+ New persona") | the new persona (`id` `c_xxxxxx`, `custom: true`). `scenario` = what the caller wants and how they behave, in plain words. `phone` picks a seeded customer (default: one who speaks `lang`). `judge` = transcript checks for Gemini; defaults: language, right action or handoff, nothing invented. Kept in Firestore `testlab_personas`. 400 if name/scenario missing or bad `lang`. |
| DELETE | `/api/testlab/personas/{id}` | | `{ deleted: id }`; custom personas only (404 for built-in p1–p12) |
| POST | `/api/testlab/run` | `{ "persona_ids": ["p1","p3"], "mode"?: "text"\|"voice", "sop"?: {"area": "refunds", "version": 2} }` (`engine` still accepted; `mode` wins) | `{ run_id }` at once; the run continues in the background. `engine` default `text` (Flash plays both sides, ~$0.05–0.3 per persona); `voice` = second Gemini Live session plays the caller over audio (FR7). `sop` tests that draft version in place of the live one. Tools always dry-run; max 8 personas. **6 Dec:** `mode: "voice"` from the UI: each persona is a real Live voice call (counts against the daily voice cap: 429 `daily_limit` if fewer calls are left than personas). While a voice persona runs, its result in `GET /api/testlab/runs/{run_id}` has `call_id` (status `running`): open `/ws/listen/{call_id}?code=…` to hear it. Response `{ run_id, persona_ids, engine, mode }`; 400 for another mode. `POST /api/sops/{area}/versions/{v}/test` also takes `mode`. |
| GET | `/api/testlab/runs` | `?limit=10` (max 50) | `[TestRun]` without transcripts, newest first: running runs plus finished runs from Firestore (survives a backend restart) |
| GET | `/api/testlab/runs/{run_id}` | | `TestRun` (see below); poll every 2 s while `status == "running"` |
| | **SOP Manager (FR8)** | | Who is acting (prototype, no auth): header `X-Saathi-Role: agent \| manager` (default agent) and optional `X-Saathi-Name: Asha` (shown in history and audit). Errors here are `{ "error": "…", "code": "tests_required" \| "needs_manager" \| "conflict" \| "not_found" \| "exists" \| "invalid" \| "no_previous" \| "already_live" }`. |
| GET | `/api/sops` | | `[{area, title, group, live_version, draft_version, status: "live"\|"draft", updated_at}]` (one row per SOP) |
| GET | `/api/sops/{area}` | | `{ live: SopVersion \| null, draft: SopVersion \| null, history: [SopVersionMeta] }` |
| GET | `/api/sops/{area}/versions/{v}` | | `SopVersion` |
| GET | `/api/sops/{area}/diff` | `?from=live&to=draft` (or version numbers) | `SopDiff` |
| POST | `/api/sops` | `SopInput` (new SOP; `title` and at least one step required, else `400 invalid`) | `SopVersion` (v1, status draft) |
| PUT | `/api/sops/{area}/draft` | `SopInput` (editor "Save draft"; creates the next draft version or updates the open one) | `{ draft: SopVersion, diff: SopDiff, conflicts: [Conflict] }` |
| POST | `/api/sops/{area}/versions/{v}/test` | `{ "persona_ids"?: [...], "engine"?: "text"\|"voice" }` (default: personas related to the SOP + regression set p1, p3, p5; text engine) | `{ run_id }`; poll `/api/testlab/runs/{run_id}`; runs against this draft only, tools in dry-run |
| POST | `/api/sops/{area}/versions/{v}/publish` | `{ "note"?: "...", "override"?: false }` | `SopVersion` (live). Without passing tests: **409 `tests_required`** `{ error, code, tests: {tested, passed, tests_passed, tests_total, run_id, stale}, can_override: true }` (latest results, so the UI can warn: "2 of 3 tests passing" / "not tested"). **6 Dec:** `{"override": true, "note": "why"}` publishes anyway (400 `note_required` without a note). The version then carries `tests_passed`, `tests_total` (null = not tested), `tests_label` ("2 of 3 tests passing" \| "not tested"), `published_with_override`, `override_note`; the `sop_audit` row has `override`, `override_note`, `summary` ("Published with 2 of 3 tests passing by Asha" / "Published without tests by Asha") and `test.{tests_passed, tests_total, label}`. 403 `needs_manager` still applies (override doesn't bypass it); 409 `conflict` if it grants more than Settings allow. Applies from the next call. |
| POST | `/api/sops/{area}/rollback` | `{ "to_version"?: 1 }` (default: previous live) | `{ live: SopVersion, discarded_version }`; 409 `no_previous` if the live version is the first one published |
| DELETE | `/api/sops/{area}/draft` | | `{ discarded_version, removed, title }`; `removed: true` when the SOP was never published and is now gone |
| GET | `/api/sop_audit` | `?area=&limit=50` | `[SopAuditEntry]` |
| GET | `/api/policies` | | `[{id, title, text, updated_at}]` |
| PUT | `/api/policies/{id}` | `{ title?, text? }` | updated policy (audited) |
| GET | `/api/glossary` | | `[{slug, term, kind, note}]`; `slug` = term lowercased, non-alphanumerics → `-` (e.g. `"Delhivery"` → `delhivery`, `"Peanut Butter 1 kg"` → `peanut-butter-1-kg`) |
| POST | `/api/glossary` | `{ term, kind, note? }` | created entry (with `slug`) |
| PUT | `/api/glossary/{slug}` | `{ term?, kind?, note? }` | updated entry |
| DELETE | `/api/glossary/{slug}` | | `{ deleted: slug }` |

SOP shapes:
```ts
type SopInput = {
  area?: string;                 // slug; generated from title for a new SOP
  title: string; group: "Orders" | "Subscriptions" | "Returns and refunds" | "Sales" | string;
  when_to_use: string; steps: string[]; allowed_tools: string[];
  handoff_rules: string[]; policies: string[];          // policy ids cited, e.g. "POL-REF-02"
};
type SopVersion = SopInput & {
  area: string; version: number; status: "live" | "draft" | "retired";
  created_by: string;            // "seed" | "insights_agent" | "sop_manager:<name>" | "<name>"
  source: "editor" | "sop_manager" | "insights" | "seed";
  request_text?: string;         // what the agent said, for the audit trail
  drafted_from?: { agent: "insights"; calls: number };   // "Drafted by the Insights agent from 6 calls"
  created_at: number; published_at?: number;
  last_test?: { run_id: string; passed: boolean; passed_count: number; total: number; at: number };
};
type SopVersionMeta = Pick<SopVersion, "version" | "status" | "created_by" | "created_at" | "published_at" | "request_text"> & {
  source?: string; last_test?: SopVersion["last_test"];
  // 6 Dec, publish with override (also in the /ws/sop "versions" message): set on versions published since then
  // (and on seeded live versions where known); null/absent on older ones.
  published_by?: string; published_with_override?: boolean;   // true = published although tests failed / weren't run
  tests_passed?: number | null; tests_total?: number | null;   // null = not tested
  tests_label?: string;                                        // "2 of 3 tests passing" | "not tested" | "3 of 3 tests passing"
  override_note?: string;
};
type SopDiff = {
  area: string; from_version: number | null; to_version: number;     // null = new SOP
  steps: { op: "same" | "added" | "removed" | "changed"; text: string; old_text?: string }[];
  fields: { field: "title" | "when_to_use" | "allowed_tools" | "handoff_rules" | "policies"; before: unknown; after: unknown }[];
};
type Conflict = {
  kind: "settings" | "policy" | "tool_missing";
  message: string;               // "Replacement is in Approval mode; the SOP cannot make it Auto"
  action_key?: string; policy_id?: string; blocking: boolean;   // blocking conflicts prevent publish
};
type SopAuditEntry = {
  ts: number; area: string; version: number;
  action: "draft_saved" | "tests_started" | "tests_run" | "published" | "rolled_back" | "draft_discarded" | "policy_updated";  // policy rows: area "policy:<id>"
  by: string; role: "agent" | "manager"; request_text?: string; diff?: SopDiff;
  test?: { run_id: string; passed: boolean }; via: "console" | "gemini_enterprise" | "insights_agent";
};
```
Rules enforced in code: `get_sop()` serves only the live version (a publish reaches new calls at once on the
same server, within 60 s on another instance); a publish needs a passing test run on that exact version; an SOP can never grant more than Settings allow (e.g. it can't make an Approval action Auto);
Insights-agent drafts enter the same draft flow.

Dashboard response:
```jsonc
{
  "headline": "Saathi resolved 71% of today's calls on its own ...",
  "tiles": { "resolved_by_ai_pct": 71, "calls": 48, "median_latency_ms": 640,
             "approvals": 6, "handoffs": 9, "revenue_saved_inr": 12586, "upsell_inr": 899,
             "cost_per_call_usd": 0.12, "cost_per_call_inr": 11.43,
             "resolution_rate_pct": 86, "resolved_calls": 64,
             "cost_per_resolved_call_usd": 0.1536, "cost_per_resolved_call_inr": 14.63,
             "human_finished_calls": 9, "human_cost_inr": 540,
             "ai_only_resolved": 64, "ai_only_cost_per_resolved_inr": 11.2,
             "repeat_calls": 18, "repeat_call_rate_pct": 24, "sample_calls": 74 },
  "human_comparison": { "human_cost_per_resolved_inr": 60, "ai_cost_per_resolved_inr": 14.63,
                        "saving_per_resolved_inr": 45.37, "ai_cost_pct_of_human": 24.4,
                        "resolved_by_ai": 64, "ai_only_resolved": 64, "ai_only_cost_per_resolved_inr": 11.2,
                        "human_finished_calls": 9, "estimated_saving_inr": 2904 },
  "reasons":   [{ "reason": "where_is_my_order", "label": "Where is my order", "count": 14 }],
  "languages": [{ "lang": "hinglish", "label": "Hinglish", "count": 20 }],
  "retention": { "requests": 8, "saved": 5, "cancelled": 3, "top_reason": "Too much product" },
  "recent":    [{ "call_id": "...", "name": "...", "lang": "...", "reason": "...", "handled_by": "ai", "outcome": "resolved", "duration_s": 108, "date": "2026-11-20",
                  "cost_usd": 0.125, "cost_inr": 11.9, "resolved": true, "repeat_call": false,
                  "revenue_saved_inr": 1798, "saved_inr": 1798, "upsell_inr": 899, "is_sample": true }]
}
```
Built from Firestore `calls` (one record per finished call; Test Call Lab calls are never stored there) and
`audit`. `range`: `today` (since midnight IST, the default) | `7d` | `30d`; 400 otherwise.
- `resolved_by_ai_pct`: calls handled by Saathi alone (`handled_by` `ai` or `ai_approval`) with outcome resolved.
- `median_latency_ms`: median over every turn in range; `null` with no calls. `approvals`: approval cards raised
  (audit `decision == "queued"`). `handoffs`: calls that went to Copilot.
  `revenue_saved_inr`: retention saves only (skip / pause / discount instead of a cancel). **Changed 5 Dec: upsells are
  no longer included**; they are `upsell_inr` (show apart, as a bonus).
  `cost_per_call_usd` / `_inr`: mean Gemini cost per call (₹ = $ × 95.23, the rate on the project's credit).
- `resolved` (per call) = the request was completed on the call: outcome `resolved`, or `handled_by: "copilot_ai"`
  (a teammate helped, then handed back). Left with a person (`copilot`, outcome `handed_off`) or `abandoned` = false.
  `resolution_rate_pct` = resolved / calls (by AI or with a teammate; `resolved_by_ai_pct` stays AI-alone).
  `cost_per_resolved_call_*` (**changed 6 Dec, ROI honesty**) = (Gemini cost of **all** calls in range + human cost
  of the calls a person finished) / resolved calls (`null` with none). A call a person finished = `handled_by:
  "copilot"` (left with the teammate, not handed back) and not `abandoned`; each costs
  `limits.human_cost_per_resolved_inr` (default ₹60). `human_finished_calls` / `human_cost_inr` show that part.
  `ai_only_resolved` = calls Saathi resolved alone (= `resolved_by_ai`); `ai_only_cost_per_resolved_inr` = Gemini cost
  of those calls / their count (`null` with none): what a call Saathi settles alone costs. Show the blended number as
  the headline and the AI-only one as a detail.
- `repeat_call` (per call) = the same customer called about the same `reason_key` within the 7 days before
  (looks back 7 days before the range start). `repeat_call_rate_pct` = repeat calls / calls.
- `human_comparison`: `human_cost_per_resolved_inr` defaults to **₹60** and is configurable as
  `limits.human_cost_per_resolved_inr` (`PUT /api/settings/limits {"human_cost_per_resolved_inr": 75}`, 0–10,000;
  also returned by `GET /api/settings` in `limits`). `ai_cost_per_resolved_inr` = `cost_per_resolved_call_inr`
  (blended, includes the human cost of person-finished calls);
  `estimated_saving_inr` = `resolved_by_ai` × (human − AI). Values are `null`/0 with no resolved calls.
- `is_sample` (per call) = seeded synthetic history (all 74 seeded calls; Firestore `calls.is_sample`), false for
  real calls. `tiles.sample_calls` = how many in range are samples, so the page can label "includes N sample calls".
- `saved_inr` = `revenue_saved_inr` (kept because the frontend already reads it).
- `reasons[].reason`: `where_is_my_order | subscription | return | address_change | refund | new_order | other`
  (from the tools used), sorted by count, `other` last. `languages[].lang`: `hinglish | hindi | tamil-english | english | other`.
- `retention.top_reason`: the commonest cancel reason among saves + cancels, or `null`.
- `recent`: last 10 calls. `handled_by`: `ai | ai_approval | copilot | copilot_ai` (handed back).
  `outcome`: `resolved | no_action | escalated | abandoned | cancelled | order_placed | handed_off` or `"Saved ₹1,798"`.
- Empty range: zeros, empty lists, `headline` "No calls yet in this range."

### Call history (6 Dec)

```jsonc
// GET /api/calls?limit=2&q=ramesh
{ "calls": [
    { "call_id": "call_8f2c", "customer_id": "c01", "name": "Ramesh Kumar", "phone_masked": "+91 98XXX XX210",
      "lang": "hinglish",                 // the language the caller mostly spoke
      "reason": "Order #4417", "reason_key": "address_change", "started_at": 1796540000000, "ended_at": 1796540124000,
      "duration_s": 124, "outcome": "resolved" | "no_action" | "handed_off" | "abandoned",
      "handled_by": "ai" | "ai_approval" | "copilot" | "copilot_ai", "handoff": false, "trigger": null, "approvals": 1,
      "cost_usd": 0.0186, "median_latency_ms": 840, "summary_en": "Ramesh moved #4417 to Indiranagar after OTP.",
      "is_sample": false, "synthetic": false, "dry_run": false,
      "has_recording": true }
  ],
  "next_cursor": "1796539000000:call_77aa" }   // null on the last page

// GET /api/calls/call_8f2c  (CallDetail = every CallListItem field + the following)
{ ...,
  "status": "ended" | "live",
  "details_available": true,             // false for seeded calls (no transcript stored)
  "transcript": [
    { "turn_id": "t1", "role": "agent", "text": "Namaste Ramesh ji…", "text_en": "Hello Ramesh ji…", "lang": "hinglish",
      "latency_ms": null, "interrupted": false, "ts": 1796540001200, "offset_ms": 1200 },
    { "turn_id": "t2", "role": "customer", "text": "Mujhe address change karna tha", "text_en": "I wanted to change my address",
      "lang": "hinglish", "ts": 1796540006900, "offset_ms": 5400 },
    { "turn_id": "t9", "role": "human", "text": "…", "text_en": "…", "lang": "english", "offset_ms": 61000 }  // teammate (Take over)
  ],
  "tool_calls": [
    { "id": "tc_12", "tool": "update_address", "args": { "order_id": "4417", "pincode": "560038" },
      "mode": "auto" | "approval" | "copilot" | "off", "status": "done" | "approved" | "rejected" | "pending_approval" | "handed_off" | "blocked" | "error" | "confirm_first",
      "policy_id": "POL-SHIP-03", "summary": "#4417 → Indiranagar, 560038", "value_inr": 0, "action_key": "update_address",
      "approval_id": null, "ts": 1796540040000, "turn_id": "t7", "offset_ms": 40000 }
  ],
  "events": [                              // Copilot / supervisor, in order
    { "kind": "handoff" | "take_over" | "say" | "whisper" | "hand_back", "by": "Asha", "text": "Supervisor took over",
      "ts": 1796540050000, "offset_ms": 50000,
      "trigger": "dispute_words",          // handoff only
      "target": "saathi" | "agent", "to": "Asha" }   // whisper only (voice whispers to a teammate: text "voice note, 3.2 s")
  ],
  "followups": [ { "channel": "whatsapp", "text": "Your address is updated…", "ts": 1796540090000 } ],
  "recording": { "available": true, "duration_s": 124.2, "format": "ogg/opus" },   // { "available": false } if none
  "summary_en": "…", "outcomes": [ { "kind": "saved", "reason": "too_much_product", "value_inr": 1798, "detail": "" } ],
  "latencies": [640, 811, 1006], "interruptions": 1, "end_reason": "caller_hangup" }
```

- **Recording** (6 Dec): every customer call, sandbox call ("Call Saathi yourself") and Test Call Lab **voice** run is
  recorded as one mono track: the caller, Saathi (exactly what the caller heard; cut at a barge-in), and the
  teammate during Take over, with real timing. `offset_ms` on turns, tool calls and events is the position in that
  recording, so the player can jump to a turn (`audio.currentTime = offset_ms / 1000`). Stored in
  `gs://saathi-recordings-<project>` (asia-south1), **deleted after 30 days**; only the backend service account can read it.
  Get a fresh URL from `GET /api/calls/{id}/recording` when the player opens (valid 10 minutes).
- Text and English lines are masked like everything else (OTPs, phone numbers).

### TestRun (Test Call Lab, FR7)

```jsonc
{
  "run_id": "tr_720902", "engine": "text", "status": "running|passed|failed", "by": "console|cli|sop_manager",
  "created_at": 1796083200000, "finished_at": 1796083320000,
  "sop": {"area": "refunds", "version": 2} | null,      // draft under test, else null (live SOPs)
  "passed": 2, "total": 3, "cost_usd": 0.31,
  "results": [{
    "persona_id": "p5", "name": "New COD order, English",  // name is on every result, from the start "detail": "Orders two products", "lang": "english",
    "sops": ["new_orders"], "scenario": "...",
    "call_id": "c_ab12cd",                                 // once the test call starts; voice runs: /ws/listen/{call_id} while running
    "status": "queued|running|passed|failed|error", "pass": true | false | null,
    "checks": [{"label": "Right tools and modes", "ok": true, "note": "get_orders Auto, create_cod_order Auto", "by": "code|gemini"}],
    "median_latency_ms": 820 | null,                       // voice engine only (end of caller speech -> first audio byte)
    "duration_s": 74.2, "cost_usd": 0.09,
    "transcript": [Turn], "tool_calls": [ToolCall], "copilot": {...} | null,   // full run only
    "error": "..."                                          // when status == "error"
  }]
}
```
Code checks (`by: "code"`): right tool + mode (6 Dec: also passes with a tool the loaded SOP allows for the same
outcome, e.g. pause instead of skip or refund instead of replacement, noted "… allowed by the SOP"; and when Settings
send the action to approval / a teammate, noted "… as Settings require"; a Copilot handoff caused by an action's
Settings mode passes "No handoff needed"), forbidden tools not used, handoff and its trigger, retention offers
within the cap ("Offers within the cap" / "No retention offers"; 6 Dec: was "One offer only"), discount within the limit, OTP before risky actions, policy IDs cited. Gemini checks (`by: "gemini"`): language,
tone, read-backs, no invented policy, and (6 Dec) **"followed the SOP"**: the judge now sees the SOP versions Saathi
loaded on that call (live or the draft under test) and checks the call against them: outcome and key rules, not
wording or step order; a reason the caller volunteered counts as asked; order is checked only for safety rules
(OTP before risky actions, read-back before update_address / refunds). Test calls never appear on the console, in approvals or in the dashboard.

