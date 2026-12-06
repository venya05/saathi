"""One Gemini Live session per call, driven through ADK run_live.

Browser (PCM16 16 kHz) --/ws/call--> LiveCall.upstream --LiveRequestQueue--> Gemini Live (native audio)
Browser <--PCM16 24 kHz + captions-- LiveCall.downstream <--run_live events--

- Hybrid end-of-speech: an energy detector on caller audio sends audio_stream_end after
  ENDPOINT_SILENCE_MS of silence (Gemini's own VAD stays on as a backstop). Its timestamp is
  "end of caller speech" for latency = end of caller speech -> first AI audio byte sent.
- Barge-in: ADK event.interrupted -> {"type":"interrupted"} so the browser flushes playback;
  the AI turn is marked interrupted in the transcript.
- Every final turn is translated to English + language-tagged by Gemini Flash in the background.
- The Live session ends the moment the browser disconnects, the caller hangs up, or the cap hits.
- Cost is logged per call (audio minutes x CLAUDE.md pricing + translation tokens).
"""
from __future__ import annotations

import array
import asyncio
import json
import logging
import math
import statistics
import time
import uuid
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect
from google.adk.agents.live_request_queue import LiveRequestQueue
from google.adk.agents.run_config import RunConfig
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from . import analytics, calls, config, copilot, dashboard, flash, guard, memory, permissions, recording, store, tools, triggers
from .agent import LANG_NAMES, build_agent, render_customer_context, render_glossary, render_sop_areas
from .hub import hub
from .privacy import mask_phone, mask_text
from .tools import masked_args

log = logging.getLogger("saathi.live")

APP_NAME = "saathi"
_session_service = InMemorySessionService()  # day 4: Agent Runtime Sessions + Memory Bank
TOOLS = tools.load_all()  # every entry is wrapped by saathi_tool -> permissions

IN_RATE, OUT_RATE = 16000, 24000
WRAP_UP_LEAD_S = 20  # ask the AI to wrap up this long before the cap
PREWARM_IDLE_S = 90  # close a pre-warmed session nobody started


def _rms(pcm: bytes) -> float:
    if len(pcm) < 2:
        return 0.0
    a = array.array("h")
    a.frombytes(pcm[: len(pcm) // 2 * 2])
    return math.sqrt(sum(v * v for v in a) / len(a))


class Endpointer:
    """Energy VAD with an adaptive noise floor. Tells us when the caller stopped talking.

    Silence needed before we declare end of turn depends on how long they spoke: a short burst
    ("Mera...") is usually a mid-sentence pause, so it needs SHORT_UTTERANCE_SILENCE_MS; a full
    sentence ends after ENDPOINT_SILENCE_MS. `hold_s` raises the minimum (OTP_SILENCE_MS while a code is read out).
    """

    def __init__(self, silence_ms: int, short_silence_ms: int, short_utterance_ms: int) -> None:
        self.silence_s = silence_ms / 1000
        self.short_silence_s = short_silence_ms / 1000
        self.short_utt_s = short_utterance_ms / 1000
        self.hold_s = 0.0  # minimum silence for the current turn (raised while an OTP is being read out)
        self.noise = 200.0
        self.speaking = False
        self.speech_start = 0.0
        self.last_voice = 0.0

    def feed(self, pcm: bytes, now: float) -> str | None:
        """-> 'start' | 'end' | None"""
        level = _rms(pcm)
        threshold = max(450.0, self.noise * 3.0)
        if level > threshold:
            self.last_voice = now
            if not self.speaking:
                self.speaking, self.speech_start = True, now
                return "start"
            return None
        # quiet frame: track the noise floor (slowly up, faster down)
        self.noise = self.noise * 0.95 + level * 0.05 if level < self.noise else self.noise * 0.995 + level * 0.005
        if self.speaking:
            spoke = self.last_voice - self.speech_start
            need = max(self.short_silence_s if spoke < self.short_utt_s else self.silence_s, self.hold_s)
            if now - self.last_voice >= need:
                self.speaking = False
                if spoke >= 0.2:  # ignore clicks / bumps
                    return "end"
        return None


class LiveCall:
    def __init__(self, ws: WebSocket, phone: str, lang_hint: str | None = None, dry_run: bool = False,
                 prewarm: bool = False) -> None:
        self.ws, self.phone, self.lang_hint, self.dry_run, self.prewarm = ws, phone, lang_hint, dry_run, prewarm
        self.t_open = time.monotonic()
        self.t_start: float | None = None  # when the call really started (start msg, or immediately)
        self.greeting_logged = False
        self.call_id = "call_" + uuid.uuid4().hex[:8]
        self.queue = LiveRequestQueue()
        self.started = time.monotonic()
        self.started_ms = int(time.time() * 1000)
        self.end_reason = "error"
        self.ws_open = True
        # turn state
        self._turn_seq = 0
        self.agent_turn: dict[str, Any] | None = None
        self.customer_partial: dict[str, Any] | None = None
        self.speech_end_at: float | None = None
        self.last_agent_end_at = 0.0
        self.turns: list[dict[str, Any]] = []
        self.latencies: list[int] = []
        self.interruptions = 0
        self.lang = lang_hint or "hinglish"
        # permission / retention state (read by permissions.py, retention.py and the tools)
        self.customer_id = ""
        self.otp: dict[str, Any] | None = None
        self.otp_codes: list[str] = []  # in memory only, so transcripts can mask them
        self._pending_inject: list[Any] = []  # callables run when Saathi's turn ends
        self.otp_verified = False
        self.offers_made = 0
        self.upsell_done = False
        self.escalated = False
        self.mood = "neutral"
        self.negative_streak = 0
        self.dispute_words: list[str] = []
        self.cancel_intent = False
        self.cancel_reason: str | None = None
        self.cancel_requests = 0       # caller turns asking to cancel (retention.py loop cap)
        self.cancelled_done = False
        self.address_readback: dict[str, Any] | None = None  # update_address read-back gate (tools/orders.py)
        self.actions_done = 0
        self.pending_approvals = 0
        self.no_sop_hits = 0
        self.sops_loaded: set[str] = set()
        self.memories: list[str] = []
        self.strip: list[str] = []  # memory strip items (memory.strip_items)
        self.memory_source = "customer_record"  # stable code: memory_bank | local | customer_record
        self.outcomes: list[dict[str, Any]] = []
        self.tool_calls: dict[str, dict[str, Any]] = {}
        self.followups: list[dict[str, Any]] = []
        self.state = "autopilot"
        self.sop_overrides: dict[str, dict[str, Any]] = {}  # Test Call Lab: area -> draft SOP version
        self.sop_docs: dict[str, dict[str, Any]] = {}       # area -> SOP get_sop served on this call
        self.testlab = False  # Test Call Lab sandbox call: not shown on the console
        self.sandbox = False  # "Call Saathi yourself" (testlab/sandbox.py): a real voice call, dry-run, scored after
        self.on_begin: Any = None   # callables set by /ws/call for sandbox calls
        self.on_end: Any = None
        # Copilot (app/copilot.py): phase waiting -> active -> handed back
        self.copilot: dict[str, Any] | None = None
        self.ai_muted = False          # Saathi's audio is not sent to the caller
        # Mute once a turn numbered above this finishes (her "a teammate is joining" sentence).
        self._mute_after_seq: int | None = None
        self.listeners: set[Any] = set()  # /ws/listen sockets (supervisor Listen / Take over)
        self._caller_ep_speaking = False
        self._human_ep = Endpointer(500, 900, 800)
        self._human_buf = bytearray()
        self._human_clock = 0.0
        self._resume_t0: float | None = None
        # cost accounting
        self.out_audio_bytes = 0
        self.in_audio_bytes = 0
        self.flash_tok_in = 0
        self.flash_tok_out = 0
        # Billed Live tokens summed over turns (each usage_metadata = one turn's whole context window).
        self.live_tok = {"in_audio": 0, "in_text": 0, "out_audio": 0, "out_text": 0, "events": 0}
        self._last_usage: Any = None
        self.transcript_chars = 0
        self._bg: set[asyncio.Task] = set()
        # recording (app/recording.py) + call history (GET /api/calls/{id})
        self.rec: recording.Recorder | None = None
        self.recording: dict[str, Any] | None = None
        self.events: list[dict[str, Any]] = []  # handoff / take_over / say / whisper / hand_back
        self._caller_speech_t: float | None = None

    # ------------------------------------------------------------------ helpers
    def _next_turn(self) -> str:
        self._turn_seq += 1
        return f"t{self._turn_seq}"

    def _elapsed(self) -> float:
        return time.monotonic() - self.started

    def _offset(self, t: float | None = None) -> int:
        """ms since the call started (= position in the recording)."""
        if self.t_start is None:
            return 0
        return max(0, int(((time.monotonic() if t is None else t) - self.t_start) * 1000))

    def note_event(self, kind: str, by: str, text: str = "", **extra: Any) -> None:
        """Copilot / supervisor event for the call history (GET /api/calls/{id} events[])."""
        self.events.append({"kind": kind, "by": by, "text": self.mask(text), "ts": int(time.time() * 1000),
                            "offset_ms": self._offset(), **extra})

    async def _send(self, msg: dict[str, Any]) -> None:
        if not self.ws_open:
            return
        try:
            await self.ws.send_text(json.dumps(msg, ensure_ascii=False))
        except Exception:
            self.ws_open = False

    async def _send_audio(self, data: bytes) -> None:
        if not self.ws_open:
            return
        try:
            await self.ws.send_bytes(data)
        except Exception:
            self.ws_open = False

    def _console(self, event: dict[str, Any]) -> None:
        if self.testlab:  # Test Call Lab calls stay off the supervisor console
            return
        hub.publish({"call_id": self.call_id, **event})

    def _spawn(self, coro) -> None:
        t = asyncio.create_task(coro)
        self._bg.add(t)
        t.add_done_callback(self._bg.discard)

    def _summary(self) -> dict[str, Any]:
        c = self.pre["customer"]
        return {
            "call_id": self.call_id, "customer_id": c["id"], "name": c["name"],
            "phone_masked": mask_phone(c["phone"]), "lang": self.main_lang(), "reason": self.reason(), "state": self.state,
            "pending_approvals": self.pending_approvals, "otp_verified": self.otp_verified, "mood": self.mood,
            "dispute_risk": triggers.dispute_risk(self),
            "started_at": self.started_ms,
            "median_latency_ms": int(statistics.median(self.latencies)) if self.latencies else None,
            "customer": {"ltv_inr": c["ltv_inr"], "channel": c["channel"],
                         "subscriptions": [s["id"] for s in self.pre["subscriptions"]]},
            "copilot": ({k: self.copilot[k] for k in ("phase", "trigger", "reason", "by", "since")}
                        if self.copilot else None),
        }

    REASON_KEYS = [  # dashboard "why customers called": first matching tool wins
        ("refund", ("refund_order", "send_replacement")), ("address_change", ("update_address",)),
        ("subscription", ("cancel_subscription", "skip_subscription", "pause_subscription", "add_to_next_box")),
        ("return", ("create_return",)), ("new_order", ("create_cod_order", "send_payment_link")),
        ("where_is_my_order", ("get_orders",)),
    ]

    def record(self, dur_s: float, cost_usd: float, outcome: str) -> dict[str, Any]:
        """One row per finished call (Firestore `calls`), the source of GET /api/dashboard."""
        c = self.pre["customer"]
        tcs = [tc for tc in self.tool_calls.values() if tc.get("status") != "running"]
        used = {tc["tool"] for tc in tcs}
        reason_key = next((k for k, tools in self.REASON_KEYS if used & set(tools)), "other")
        approvals_n = sum(1 for tc in tcs if tc.get("mode") == "approval" and tc.get("status") in ("pending_approval", "approved", "rejected", "done"))
        cop = self.copilot
        handled_by = ("copilot_ai" if cop and cop.get("phase") == "handed_back" else "copilot" if cop
                      else "ai_approval" if approvals_n else "ai")
        return {
            "call_id": self.call_id, "customer_id": c["id"], "name": c["name"], "phone_masked": mask_phone(c["phone"]),
            "lang": self.main_lang(), "reason": self.reason() or "Call", "reason_key": reason_key,
            "started_at": self.started_ms, "ended_at": int(time.time() * 1000), "duration_s": round(dur_s),
            "date": dashboard.ist_date(self.started_ms),
            "outcome": outcome, "handled_by": handled_by, "handoff": bool(cop),
            "trigger": cop["trigger"] if cop else None, "approvals": approvals_n,
            "median_latency_ms": int(statistics.median(self.latencies)) if self.latencies else None,
            "latencies": list(self.latencies), "interruptions": self.interruptions,
            "cost_usd": round(cost_usd, 4), "outcomes": list(self.outcomes),
            "tools": [f"{tc['tool']}:{tc.get('mode')}:{tc.get('status')}" for tc in tcs],
            "end_reason": self.end_reason, "dry_run": self.dry_run, "synthetic": False, "is_sample": False,
            "recording": self.recording,
        }

    def details(self) -> dict[str, Any]:
        """Full call for the call history (Firestore `call_details/{call_id}`, GET /api/calls/{id})."""
        keep = ("turn_id", "role", "text", "text_en", "lang", "latency_ms", "interrupted", "ts", "offset_ms")
        tcs = [tc for tc in self.tool_calls.values() if tc.get("status") != "running"]
        return {
            "call_id": self.call_id,
            "transcript": [{k: t[k] for k in keep if k in t} for t in self.turns],
            "tool_calls": [{**{k: tc.get(k) for k in ("id", "tool", "args", "mode", "status", "policy_id", "summary",
                                                      "value_inr", "action_key", "approval_id", "ts", "turn_id")},
                            "offset_ms": max(0, (tc.get("ts") or self.started_ms) - self.started_ms)} for tc in tcs],
            "events": list(self.events),
            "followups": [{**f, "text": self.mask(f["text"])} for f in self.followups],
        }

    def main_lang(self) -> str:
        """The language the caller mostly spoke (words per tagged caller turn), for call labels and the call log.
        self.lang stays the language of the latest turn (what Saathi replies in)."""
        words: dict[str, int] = {}
        for t in self.turns:
            if t["role"] == "customer" and t.get("lang") and t["lang"] != "other":
                words[t["lang"]] = words.get(t["lang"], 0) + max(1, len((t.get("text") or "").split()))
        if not words:
            return self.lang
        top = max(words.values())
        tied = {k for k, v in words.items() if v == top}
        return self.lang if self.lang in tied else max(words, key=words.get)

    # Tools that only prepare or wrap up; on their own they don't handle the caller's request.
    NOT_HANDLING = {"get_sop", "send_otp", "verify_otp", "send_followup", "handoff_to_human"}

    def outcome(self) -> str:
        """abandoned (Live error) | handed_off | resolved (a tool answered or did something) | no_action."""
        if self.end_reason == "error":
            return "abandoned"
        if self.escalated:
            return "handed_off"
        handled = any(tc["tool"] not in self.NOT_HANDLING and tc.get("status") in ("done", "approved")
                      for tc in self.tool_calls.values())
        return "resolved" if handled else "no_action"

    def sop_list(self, live: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Live SOPs, with any test-only overrides (Test Call Lab runs a draft in place of the live one)."""
        by_area = {s["area"]: s for s in live}
        by_area.update(self.sop_overrides)
        return list(by_area.values())

    def memory_items(self) -> list[str]:
        """Memory strip: <= 3 short third-person items (memory.strip_items), else current-record items."""
        return self.strip or memory.record_items(self.pre)

    def _memory_event(self) -> None:
        items = self.memory_items()
        from_memory = set(items) - set(memory.record_items(self.pre))  # all memories dropped -> record only
        code = self.memory_source if self.memories and from_memory else "customer_record"
        self._console({"type": "memory", "items": items,
                       "source_code": code, "source": memory.SOURCE_LABELS.get(code, code)})

    async def _build_strip(self) -> None:
        self.strip = await memory.strip_items(self.memories, self.pre, self)
        if self.t_start is not None and self.call_id in hub.calls:  # call already on the console: update the strip
            self._memory_event()

    # ------------------------------------------------------------------ hooks for tools / approvals
    REASON_LABELS = {
        "cancel_subscription": "Cancel subscription", "skip_subscription": "Subscription change",
        "pause_subscription": "Pause subscription",
        "add_to_next_box": "Subscription", "create_return": "Return", "create_cod_order": "New order",
        "send_payment_link": "Payment link", "create_ticket": "Ticket", "handoff_to_human": "Handoff",
        "change_payment_details": "Payment details",
    }

    def reason(self) -> str | None:
        """Short label for the calls list, e.g. "Order #4417", "Refund ₹4,000"."""
        for tc in reversed(list(self.tool_calls.values())):
            tool, args = tc["tool"], tc.get("args") or {}
            if tool in ("get_sop", "search_policy", "send_otp", "verify_otp", "send_followup"):
                continue
            if tool == "refund_order" and args.get("amount_inr"):
                try:
                    return f"Refund ₹{int(args['amount_inr']):,}"
                except (TypeError, ValueError):
                    return "Refund"
            if args.get("order_id"):
                return f"Order #{args['order_id']}"
            if tool == "get_orders":
                open_ = [o for o in self.pre["orders"] if o["status"] in ("placed", "packed", "shipped")]
                return f"Order #{open_[0]['id']}" if len(open_) == 1 else "Order status"
            return self.REASON_LABELS.get(tool, tool.replace("_", " ").capitalize())
        return None

    def publish_summary(self) -> None:
        if self.call_id in hub.calls:
            hub.calls[self.call_id] = self._summary()
            hub.publish({"type": "call_updated", "call": hub.calls[self.call_id]})

    def emit_tool(self, tc: dict[str, Any]) -> None:
        """Tool-call chip on the console (same id updates the same chip)."""
        tc = {**tc, "turn_id": f"t{self._turn_seq}", "agent_identity": config.AGENT_IDENTITY}
        self.tool_calls[tc["id"]] = tc
        self._console({"type": "tool_call", **tc})
        if tc["status"] not in ("running",):
            log.info("[%s] TOOL %s [%s/%s] %s", self.call_id, tc["tool"], tc.get("mode"), tc["status"], tc.get("summary", ""))
            self.publish_summary()

    async def customer_status(self, state: str) -> None:
        await self._send({"type": "status", "state": state})

    async def push_followup(self, text: str, channel: str | None = None) -> None:
        msg = {"channel": channel or self.pre["customer"]["channel"], "text": text, "ts": int(time.time() * 1000)}
        self.followups.append(msg)
        await self._send({"type": "followup", **msg})
        # Console sees follow-ups masked (the full OTP code goes only to the customer socket).
        self._console({"type": "followup", **msg, "text": self.mask(text)})
        if not self.dry_run:
            self._spawn(store.add_doc("followups", {"call_id": self.call_id, "customer_id": self.customer_id,
                                                    **msg, "text": self.mask(text)}))

    def mask(self, text: str) -> str:
        return mask_text(text, self.otp_codes)

    def inject_after_turn(self, text: str, max_wait_s: float = 2.5) -> None:
        """Like inject(), but lets Saathi finish her current sentence first (max max_wait_s)."""
        self.after_turn(lambda: self.inject(text), max_wait_s)

    def after_turn(self, fn: Any, max_wait_s: float = 2.5) -> None:
        """Run fn when Saathi's current turn ends (or after max_wait_s); at once if she is not speaking."""
        if self.agent_turn is None:
            fn()
            return
        self._pending_inject.append(fn)

        async def flush_later() -> None:
            await asyncio.sleep(max_wait_s)
            self._flush_injects()

        self._spawn(flush_later())

    def _flush_injects(self) -> None:
        while self._pending_inject:
            self._pending_inject.pop(0)()

    def inject(self, text: str) -> None:
        """System message into the live conversation (approval results, supervisor notes)."""
        if not self.queue.closed:
            self.queue.send_content(types.Content(role="user", parts=[types.Part(text=text)]))

    def log_outcome(self, kind: str, reason: str | None = None, value_inr: int = 0, detail: str = "") -> None:
        self.outcomes.append({"kind": kind, "reason": reason, "value_inr": value_inr, "detail": detail})
        log.info("[%s] OUTCOME %s reason=%s value=Rs %s %s", self.call_id, kind, reason, value_inr, detail)

    # ------------------------------------------------------------------ Copilot (see app/copilot.py)
    async def handoff(self, reason: str, trigger: str, prepared: dict[str, Any] | None = None,
                      plan: Any = None, by: str | None = None, immediate: bool = False, announce: str | None = None) -> None:
        """Switch the call to Copilot. Saathi first tells the caller a teammate is coming (unless
        `immediate`, i.e. a supervisor pressed Take over), then goes quiet. From a tool, the tool result
        tells her what to say; from a trigger, `announce` is injected once her current sentence ends."""
        if self.copilot and self.copilot["phase"] in ("waiting", "active"):
            if prepared and not self.copilot.get("prepared"):
                self.copilot.update(prepared=prepared, plan=plan)
            return
        self.escalated = True
        self.state = "copilot"
        self.copilot = {"phase": "waiting", "trigger": trigger, "reason": reason, "by": by, "since": int(time.time() * 1000),
                        "prepared": prepared, "plan": plan, "turn_index": len(self.turns), "actions": [], "brief": None}
        await self.customer_status("human")
        if immediate:
            await self._mute_now()
        elif announce:
            def send_announcement() -> None:
                self.inject(announce)
                self._mute_after_seq = self._turn_seq  # her NEXT turn is the announcement
            self._mute_after_seq = 10 ** 9  # not before the announcement
            self.after_turn(send_announcement)
            self._spawn(self._mute_soon(fallback_s=12.0))
        else:  # tool result: the current (or next) turn carries the announcement
            self._mute_after_seq = (int(self.agent_turn["turn_id"][1:]) - 1) if self.agent_turn else self._turn_seq
            self._spawn(self._mute_soon(fallback_s=8.0))
        # Fast placeholder now; the Flash brief replaces it a moment later.
        self._emit_brief({"summary": reason, "suggested_reply": "", "suggested_reply_en": "", "suggested_policy": None})
        self._spawn(self._brief())
        self._spawn(self._no_human_fallback())
        self.note_event("handoff", by or "Saathi", reason, trigger=trigger)
        self.publish_summary()
        log.info("[%s] HANDOFF (%s): %s", self.call_id, trigger, reason)

    async def take_over(self, by: str = "supervisor") -> None:
        if not self.copilot or self.copilot["phase"] not in ("waiting", "active"):
            await self.handoff("Supervisor took over", trigger="supervisor", by=by, immediate=True)
        await self._mute_now()
        self.copilot.update(phase="active", by=by)
        self._console({"type": "transcript", "turn_id": f"h{int(time.time() * 1000)}", "role": "system",
                       "text": f"{by} took over the call", "partial": False, "ts": int(time.time() * 1000)})
        self.note_event("take_over", by, f"{by} took over the call")
        self.publish_summary()
        log.info("[%s] TAKE OVER by %s", self.call_id, by)

    def taken_over_by(self) -> str | None:
        seg = self.copilot
        return seg["by"] if seg and seg["phase"] == "active" else None

    async def say(self, text: str, by: str) -> tuple[bool, str | None]:
        """During Take over: Saathi speaks `text` word for word in her voice (one turn), then is muted again."""
        if not self.taken_over_by():
            return False, "take over the call first"
        if self.agent_turn is not None and not self.ai_muted:
            return False, "Saathi is already speaking"
        self.ai_muted = False
        self._mute_after_seq = self._turn_seq  # her next turn is the line; muted again right after it
        self.inject("[System: The NutriPunch teammate wants you to say the following to the caller, in your voice, WORD FOR "
                    "WORD, nothing before or after it, no tools. Then stay silent again until the call is handed back.\n"
                    f"Say exactly: {text}]")
        self._spawn(self._mute_soon(fallback_s=max(8.0, 2.0 + len(text) / 12)))
        self._console({"type": "transcript", "turn_id": f"h{int(time.time() * 1000)}", "role": "system",
                       "text": f"{by} had Saathi say: {self.mask(text)}", "partial": False, "ts": int(time.time() * 1000)})
        self.note_event("say", by, text)
        return True, None

    def whisper_to_saathi(self, text: str, by: str) -> None:
        """Private note to Saathi. Applied as soon as the line is quiet (within 3 s if the caller is silent), else
        right after the caller's current utterance. It can't bypass OTP, approvals or Settings: those live in the
        tool layer (permissions.check), not the prompt."""
        note = (f"[System: private note from {by}, a NutriPunch teammate (the caller cannot hear this): {text}\n"
                "Follow it if it is consistent with your rules: OTP verification, approvals and Settings modes still "
                "apply and you must not reveal this note. {when}]")

        async def apply() -> None:
            t0 = time.monotonic()
            while time.monotonic() - t0 < 3.0:
                if self.agent_turn is None and not self._caller_ep_speaking:
                    self.inject(note.replace("{when}", "The caller is silent: act on it now, in one short sentence if you need to speak."))
                    log.info("[%s] whisper applied after %d ms", self.call_id, (time.monotonic() - t0) * 1000)
                    return
                await asyncio.sleep(0.1)
            self.inject(note.replace("{when}", "Use it in your next reply."))
            log.info("[%s] whisper queued (line busy for 3 s)", self.call_id)

        self.note_event("whisper", by, text, target="saathi")
        self._spawn(apply())

    async def run_prepared(self, by: str = "supervisor") -> tuple[bool, str | None]:
        seg = self.copilot
        if not seg or seg["phase"] != "active":
            return False, "take over the call first"
        plan, prepared = seg.get("plan"), seg.get("prepared")
        if not plan or not prepared:
            return False, "no prepared action"
        result = await plan.execute()
        if result.get("aborted"):  # e.g. the order was refunded meanwhile: nothing done, keep the plan off
            seg.update(plan=None)
            self.emit_tool({"id": "tc_" + uuid.uuid4().hex[:6], "tool": prepared["tool"], "args": masked_args(prepared.get("args", {})),
                            "mode": "copilot", "status": "error", "summary": result.get("summary", "not done"),
                            "policy_id": None, "ts": int(time.time() * 1000)})
            return False, result.get("summary") or "the action was not carried out"
        self.actions_done += 1
        seg["actions"].append(result.get("summary") or prepared.get("label") or prepared["tool"])
        seg.update(plan=None)
        permissions.audit(self, prepared["tool"], prepared.get("args", {}),
                          permissions.Decision("allowed", "copilot", f"{by} ran the prepared action", key=None))
        self.emit_tool({"id": "tc_" + uuid.uuid4().hex[:6], "tool": prepared["tool"], "args": masked_args(prepared.get("args", {})),
                        "mode": "copilot", "status": "done", "summary": f"{result.get('summary', prepared.get('label'))} · by {by}",
                        "policy_id": None, "ts": int(time.time() * 1000)})
        return True, None

    async def hand_back(self, note: str, by: str = "supervisor") -> tuple[bool, str | None]:
        seg = self.copilot
        if not seg or seg["phase"] not in ("waiting", "active"):
            return False, "call is not in Copilot"
        pending = self._flush_human_speech()
        if pending is not None:  # let the teammate's last words reach the hand-back note
            try:
                await asyncio.wait_for(asyncio.shield(pending), timeout=4)
            except asyncio.TimeoutError:
                pass
        seg.update(phase="handed_back", note=note)
        self.state = "autopilot"
        self.ai_muted = False
        self._mute_after_seq = None
        self._resume_t0 = time.monotonic()
        await self.customer_status("ai")
        self.inject(copilot.hand_back_note(self, note))
        self._console({"type": "transcript", "turn_id": f"h{int(time.time() * 1000)}", "role": "system",
                       "text": f"{by} handed the call back to Saathi" + (f": {note}" if note else ""),
                       "partial": False, "ts": int(time.time() * 1000)})
        self.note_event("hand_back", by, note)
        self.publish_summary()
        log.info("[%s] HAND BACK by %s: %s", self.call_id, by, note)
        return True, None

    async def human_audio(self, pcm24k: bytes) -> None:
        """Supervisor's mic during Take over: relay to the caller; transcribe each utterance."""
        if not self.copilot or self.copilot["phase"] != "active":
            return
        await self._send_audio(pcm24k)
        if self.rec:
            self.rec.add_live("human", pcm24k, OUT_RATE, time.monotonic())
        self._human_buf.extend(pcm24k)
        self._human_clock += len(pcm24k) / (OUT_RATE * 2)  # audio time, robust to bursty network delivery
        if self._human_ep.feed(pcm24k, self._human_clock) == "end":
            self._flush_human_speech()
        elif not self._human_ep.speaking and len(self._human_buf) > 24000 * 2 * 1:
            del self._human_buf[: len(self._human_buf) - 24000]  # keep ~0.5 s of lead-in, drop silence

    def _flush_human_speech(self) -> asyncio.Task | None:
        """Transcribe the buffered utterance in the background; returns the task (None if too short)."""
        pcm, self._human_buf = bytes(self._human_buf), bytearray()
        if len(pcm) < 24000 * 2 * 0.3:
            return None
        turn = {"turn_id": self._next_turn(), "role": "human", "text": "…", "ts": int(time.time() * 1000),
                "offset_ms": self._offset(time.monotonic() - len(pcm) / (OUT_RATE * 2))}
        self.turns.append(turn)

        async def work() -> None:
            r = await copilot.transcribe(self, pcm)
            if not r["text"]:
                self.turns.remove(turn)
                return
            turn.update(text=self.mask(r["text"]), text_en=self.mask(r["en"]), lang=r["lang"])
            self.transcript_chars += len(r["text"])
            self._console({"type": "transcript", **turn, "partial": False})

        task = asyncio.create_task(work())
        self._bg.add(task)
        task.add_done_callback(self._bg.discard)
        return task

    def attach_listener(self, ws: Any) -> None:
        self.listeners.add(ws)

    def detach_listener(self, ws: Any) -> None:
        self.listeners.discard(ws)

    def _to_listeners(self, pcm24k: bytes) -> None:
        for ws in list(self.listeners):
            self._spawn(self._send_listener(ws, pcm24k))

    async def _send_listener(self, ws: Any, data: bytes) -> None:
        try:
            await ws.send_bytes(data)
        except Exception:
            self.listeners.discard(ws)

    async def _agent_audio(self, data: bytes) -> None:
        if self.ai_muted:
            return
        if self._resume_t0 is not None:
            log.info("[%s] Saathi speaking again %d ms after hand back", self.call_id, (time.monotonic() - self._resume_t0) * 1000)
            self._resume_t0 = None
        await self._send_audio(data)
        if self.rec:
            self.rec.add_playback(data, OUT_RATE, time.monotonic())
        if self.listeners:
            self._to_listeners(data)

    async def _mute_now(self) -> None:
        if self.ai_muted:
            return
        self.ai_muted = True
        self._mute_after_seq = None
        if self.agent_turn is not None:  # cut her off and flush the caller's player
            if self.rec:
                self.rec.cut_playback(time.monotonic())
            await self._send({"type": "interrupted", "turn_id": self.agent_turn["turn_id"]})
            await self.finish_agent_turn(time.monotonic(), interrupted=True)
        self.inject("[System: A NutriPunch teammate is now speaking with the caller. Stay completely silent and do not call "
                    "any tools until you receive a [System] message that hands the call back to you.]")

    async def _mute_soon(self, fallback_s: float = 0.0) -> None:
        """Mute after the announcement turn, or after fallback_s if she never started one."""
        if fallback_s:
            await asyncio.sleep(fallback_s)
            if self._mute_after_seq is None:  # already muted (or handed back)
                return
        if self.copilot and self.copilot["phase"] in ("waiting", "active"):
            await self._mute_now()

    async def _brief(self) -> None:
        b = await copilot.make_brief(self, self.copilot["trigger"], self.copilot["reason"])
        if self.copilot:
            self._emit_brief(b)

    def _emit_brief(self, b: dict[str, Any]) -> None:
        seg = self.copilot or {}
        seg["brief"] = b
        prepared = seg.get("prepared")
        self._console({"type": "copilot_brief", **b, "trigger": seg.get("trigger"), "phase": seg.get("phase"),
                       "prepared_action": ({"tool": prepared["tool"], "args": masked_args(prepared.get("args", {})),
                                            "label": prepared.get("label") or prepared["tool"],
                                            "otp_verified": bool(self.otp_verified)}
                                           if prepared and seg.get("plan") else None)})

    async def suggest_next(self) -> None:
        """After each caller turn in Copilot: refresh the suggested reply for the human."""
        if self.copilot and self.copilot["phase"] in ("waiting", "active"):
            self._spawn(self._brief())

    async def _no_human_fallback(self) -> None:
        seg = self.copilot
        await asyncio.sleep(config.COPILOT_NO_HUMAN_S)
        if self.copilot is seg and seg["phase"] == "waiting":
            log.info("[%s] no teammate took over in %ss; Saathi resumes", self.call_id, config.COPILOT_NO_HUMAN_S)
            await self.hand_back("No teammate was free. Apologise, create a ticket so a teammate calls back today, "
                                 "and tell the caller when to expect the call.", by="system")

    # ------------------------------------------------------------------ run
    async def run(self) -> None:
        self.pre, glossary, tool_names, sops = await asyncio.gather(
            store.preload(self.phone), store.glossary(), permissions.available_tools(list(TOOLS)), store.live_sops())
        t_pre = time.monotonic()
        if not self.pre:
            await self._send({"type": "error", "message": "Unknown caller number (demo uses seeded customers)."})
            await self.ws.close()
            return
        cust = self.pre["customer"]
        self.customer_id = cust["id"]
        self.lang = self.lang_hint or cust["preferred_language"]
        calls.active[self.call_id] = self
        if not self.testlab:  # Memory Bank (or local fallback); time-boxed so the greeting is never late
            self.memories, self.memory_source = await memory.recall(cust["id"])
            self.pre["memories"] = self.memories
            log.info("[%s] recalled %d memories (%s) in %d ms", self.call_id, len(self.memories), self.memory_source,
                     (time.monotonic() - t_pre) * 1000)
            if self.memories:
                self._spawn(self._build_strip())

        session = await _session_service.create_session(
            app_name=APP_NAME, user_id=cust["id"], session_id=self.call_id,
            state={"customer_context": render_customer_context(self.pre),
                   "opening_language": LANG_NAMES.get(self.lang, "Hinglish"),
                   "glossary": render_glossary(glossary),
                   "sop_areas": render_sop_areas(self.sop_list(sops))},
        )
        # Integrations screen: a switched-off connector removes its tools from this call's agent.
        self.runner = Runner(app_name=APP_NAME, agent=build_agent([TOOLS[n] for n in tool_names]),
                             session_service=_session_service)
        log.info("[%s] tools: %s", self.call_id, ", ".join(tool_names))
        run_config = RunConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=config.VOICE_NAME))),
            input_audio_transcription=types.AudioTranscriptionConfig(custom_vocabulary=[g["term"] for g in glossary][:100] or None),
            output_audio_transcription=types.AudioTranscriptionConfig(),
            # Server VAD is the relaxed backstop; our endpointer drives fast end-of-turn. Start-of-speech
            # stays HIGH so barge-in is fast; end-of-speech is LOW + SERVER_VAD_SILENCE_MS (1.5 s) so mid-sentence
            # pauses and pauses between OTP digits survive.
            realtime_input_config=types.RealtimeInputConfig(automatic_activity_detection=types.AutomaticActivityDetection(
                start_of_speech_sensitivity=types.StartSensitivity.START_SENSITIVITY_HIGH,
                end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_LOW,
                prefix_padding_ms=40, silence_duration_ms=config.SERVER_VAD_SILENCE_MS)),
        )

        # Connect the Live session now (pre-warm): ADK opens the Gemini websocket as soon as the
        # event pump starts, before the caller has pressed Call.
        downstream = asyncio.create_task(self.downstream(session.user_id, session.id, run_config), name="downstream")
        tasks = {downstream}
        try:
            if self.prewarm:
                await self._send({"type": "ready"})
                log.info("[%s] pre-warmed for %s in %d ms (preload %d ms); waiting for start", self.call_id,
                         mask_phone(cust["phone"]), (time.monotonic() - self.t_open) * 1000, (t_pre - self.t_open) * 1000)
                if not await self.wait_for_start(downstream):
                    return
            self.begin(t_pre)
            tasks |= {asyncio.create_task(self.upstream(), name="upstream"),
                      asyncio.create_task(self.cap_timer(), name="cap")}
            started = {"type": "call_started", "call_id": self.call_id, "brand": "NutriPunch",
                       "customer": {"first_name": cust["name"].split()[0]}, "max_seconds": config.CALL_MAX_SECONDS}
            if self.sandbox:  # the Test Call Lab run this call becomes (testlab/sandbox.py)
                started.update(sandbox=True, run_id=getattr(self, "sandbox_run_id", None))
            await self._send(started)
            await self._send({"type": "language", "lang": self.lang, "label": flash.LANG_LABELS.get(self.lang, self.lang)})
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                if t.exception() and not isinstance(t.exception(), (WebSocketDisconnect, asyncio.CancelledError)):
                    log.error("[%s] %s failed: %r", self.call_id, t.get_name(), t.exception())
        finally:
            await self.close(tasks)

    async def wait_for_start(self, downstream: asyncio.Task) -> bool:
        """Pre-warm: hold the connected Live session until the caller taps Call (or leaves / idles out)."""
        deadline = self.t_open + PREWARM_IDLE_S
        while True:
            if downstream.done():
                self.end_reason = "error"
                return False
            try:
                msg = await asyncio.wait_for(self.ws.receive(), timeout=max(0.1, deadline - time.monotonic()))
            except asyncio.TimeoutError:
                self.end_reason = "prewarm_idle"
                return False
            except (WebSocketDisconnect, RuntimeError):
                self.ws_open, self.end_reason = False, "prewarm_closed"
                return False
            if msg["type"] == "websocket.disconnect":
                self.ws_open, self.end_reason = False, "prewarm_closed"
                return False
            if msg.get("text"):
                try:
                    if json.loads(msg["text"]).get("type") == "start":
                        return True
                except ValueError:
                    pass
            # audio before start is ignored

    def begin(self, t_pre: float) -> None:
        cust = self.pre["customer"]
        if not self.testlab or self.sandbox:  # counts against VOICE_CALLS_PER_DAY (guard.py) when the call really starts
            asyncio.create_task(guard.count_voice(1, self.call_id))
        if self.on_begin:
            try:
                self.on_begin(self)
            except Exception:
                log.exception("[%s] on_begin failed", self.call_id)
        self.t_start = time.monotonic()
        self.started = self.t_start
        self.started_ms = int(time.time() * 1000)
        if config.RECORDINGS_BUCKET:  # customer, sandbox and voice test calls (text runs never get here)
            self.rec = recording.Recorder(self.t_start)
        log.info("[%s] call started: %s (%s) lang=%s model=%s@%s prewarm=%s", self.call_id, cust["name"],
                 mask_phone(cust["phone"]), self.lang, config.LIVE_MODEL, config.GEMINI_LOCATION, self.prewarm)
        summary = self._summary()
        if not self.testlab:
            hub.calls[self.call_id] = summary
            hub.publish({"type": "call_started", "call": summary})
        self._memory_event()
        # Make Saathi speak first (consent + greeting).
        self.queue.send_content(types.Content(role="user", parts=[types.Part(text="[Call connected. Say the opening line now.]")]))

    async def close(self, tasks: set[asyncio.Task]) -> None:
        # End the Gemini Live session immediately: close the queue and cancel the event pump
        # (cancelling run_live exits ADK's connect() context and closes the Live websocket).
        self.queue.close()
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for t in list(self._bg):
            t.cancel()
        calls.active.pop(self.call_id, None)
        if self.t_start is None:  # pre-warmed but never started: nothing billed, nothing to announce
            log.info("[%s] pre-warmed Live session closed unused (reason=%s, open %.1fs)", self.call_id,
                     self.end_reason, time.monotonic() - self.t_open)
            if self.ws_open:
                try:
                    await self.ws.close()
                except Exception:
                    pass
            return
        dur = self._elapsed()
        log.info("[%s] Live session closed after %.1fs (reason=%s)", self.call_id, dur, self.end_reason)

        cost = self.cost(dur)
        t = cost["tok"]
        log.info(
            "[%s] COST $%.4f (%s) | live $%.4f: in audio %d + text %d tok, out audio %d + text %d tok over %d turns "
            "| transcription ~%d tok ($%.5f) | translate %d/%d tok ($%.5f) | %.1f min, caller audio %.1fs, "
            "Saathi audio %.2f min | median_latency=%s ms interruptions=%d",
            self.call_id, cost["total_usd"], cost["source"], cost["live_usd"], t["in_audio"], t["in_text"], t["out_audio"],
            t["out_text"], t["events"], cost["transcribe_tok"], cost["transcribe_usd"], self.flash_tok_in, self.flash_tok_out,
            cost["flash_usd"], cost["in_min"], self.in_audio_bytes / (IN_RATE * 2), cost["out_min"],
            int(statistics.median(self.latencies)) if self.latencies else "-", self.interruptions,
        )
        await self._send({"type": "call_ended", "reason": self.end_reason})
        if self.call_id in hub.calls:
            hub.calls[self.call_id] = self._summary()
        outcome = self.outcome()
        self._console({"type": "call_ended", "outcome": outcome, "cost_usd": round(cost["total_usd"], 4),
                       "duration_s": round(dur), "median_latency_ms": int(statistics.median(self.latencies)) if self.latencies else None})
        hub.calls.pop(self.call_id, None)
        if self.ws_open:
            try:
                await self.ws.close()
            except Exception:
                pass
        self.recording = await recording.save(self.rec, self.call_id)
        self.rec = None
        if not self.testlab:
            await self.persist(dur, cost["total_usd"], outcome)
        if self.on_end:  # sandbox: score + save as a Test Call Lab run
            try:
                await self.on_end(self, dur)
            except Exception:
                log.exception("[%s] on_end failed", self.call_id)

    async def persist(self, dur: float, cost_usd: float, outcome: str) -> None:
        """After the caller is gone: call summary, call record (Firestore -> dashboard), BigQuery row (Pub/Sub ->
        saathi.calls -> Insights agent), and new memories (Memory Bank or local)."""
        lines = [f"{who}: {text}" for who, text in memory._transcript(self)]
        summary, ti, to = await flash.summarize_call(lines)
        self.flash_tok_in += ti
        self.flash_tok_out += to
        rec = self.record(dur, cost_usd, outcome)
        rec["summary_en"] = summary
        rec["turns"] = len([t for t in self.turns if t["role"] in ("customer", "agent")])
        try:
            await store.set_doc("calls", self.call_id, rec)
            await store.set_doc("call_details", self.call_id, self.details())
        except Exception as e:
            log.warning("[%s] call record write failed: %s", self.call_id, e)
        analytics.publish_call({k: v for k, v in rec.items() if k != "recording"})
        await memory.remember(self)

    def add_usage(self, u: Any) -> None:
        """One Live turn's billed tokens, split by modality (falls back to TEXT when no breakdown)."""
        def split(details: Any, total: int) -> tuple[int, int]:
            audio = sum((d.token_count or 0) for d in (details or []) if str(getattr(d.modality, "value", d.modality)) == "AUDIO")
            return audio, max(0, total - audio)

        p_audio, p_text = split(u.prompt_tokens_details, (u.prompt_token_count or 0) + (u.tool_use_prompt_token_count or 0))
        resp_total = getattr(u, "response_token_count", None) or getattr(u, "candidates_token_count", None) or 0
        resp_details = getattr(u, "response_tokens_details", None) or getattr(u, "candidates_tokens_details", None)
        r_audio, r_text = split(resp_details, resp_total)
        t = self.live_tok
        t["in_audio"] += p_audio
        t["in_text"] += p_text
        t["out_audio"] += r_audio
        t["out_text"] += r_text + (u.thoughts_token_count or 0)
        t["events"] += 1

    def cost(self, dur_s: float) -> dict[str, Any]:
        """Gemini cost of this call at Vertex list prices (config.py). Uses the billed token counts Gemini
        reports per turn; if none arrived, estimates from audio length at 25 tokens/s (no context re-billing)."""
        t = dict(self.live_tok)
        source = "billed tokens"
        if not t["events"]:
            source = "estimate (no usage metadata)"
            t["in_audio"] = int(dur_s * config.AUDIO_TOKENS_PER_S)
            t["out_audio"] = int(self.out_audio_bytes / (OUT_RATE * 2) * config.AUDIO_TOKENS_PER_S)
        live_usd = (t["in_audio"] * config.LIVE_USD_PER_MTOK_IN_AUDIO + t["in_text"] * config.LIVE_USD_PER_MTOK_IN_TEXT
                    + t["out_audio"] * config.LIVE_USD_PER_MTOK_OUT_AUDIO + t["out_text"] * config.LIVE_USD_PER_MTOK_OUT_TEXT) / 1e6
        # Audio-to-text transcription is billed at the text output rate (~4 chars per token).
        transcribe_tok = self.transcript_chars // 4
        transcribe_usd = transcribe_tok * config.LIVE_USD_PER_MTOK_OUT_TEXT / 1e6
        flash_usd = flash.cost_usd(self.flash_tok_in, self.flash_tok_out)
        return {"source": source, "tok": t, "live_usd": live_usd, "transcribe_tok": transcribe_tok,
                "transcribe_usd": transcribe_usd, "flash_usd": flash_usd,
                "in_min": dur_s / 60, "out_min": self.out_audio_bytes / (OUT_RATE * 2) / 60,
                "total_usd": live_usd + transcribe_usd + flash_usd}

    # ------------------------------------------------------------------ browser -> Gemini
    async def upstream(self) -> None:
        ep = Endpointer(config.ENDPOINT_SILENCE_MS, config.SHORT_UTTERANCE_SILENCE_MS, config.SHORT_UTTERANCE_MS)
        mime = f"audio/pcm;rate={IN_RATE}"
        while True:
            try:
                msg = await self.ws.receive()
            except (WebSocketDisconnect, RuntimeError):
                self.ws_open = False
                self.end_reason = "caller_hangup"
                return
            if msg["type"] == "websocket.disconnect":
                self.ws_open = False
                self.end_reason = "caller_hangup"
                return
            if msg.get("bytes"):
                data = msg["bytes"]
                self.in_audio_bytes += len(data)
                self.queue.send_realtime(types.Blob(data=data, mime_type=mime))
                now = time.monotonic()
                if self.rec:
                    self.rec.add_live("caller", data, IN_RATE, now)
                ep.hold_s = config.OTP_SILENCE_MS / 1000 if self.otp_pending() else 0.0
                was = ep.speaking
                ev = ep.feed(data, now)
                if ep.speaking and not was:
                    self._caller_speech_t = now
                self._caller_ep_speaking = ep.speaking
                if self.listeners and ep.speaking:
                    self._to_listeners(copilot.up_16k_to_24k(data))
                if ev == "end":
                    self.speech_end_at = ep.last_voice
                    self.queue.send_audio_stream_end()  # hybrid VAD: reply now, don't wait for server VAD
            elif msg.get("text"):
                try:
                    m = json.loads(msg["text"])
                except ValueError:
                    continue
                if m.get("type") == "end":
                    self.end_reason = "caller_hangup"
                    return
                if m.get("type") == "request_human":
                    self.queue.send_content(types.Content(role="user", parts=[types.Part(
                        text="[System: the caller pressed 'Talk to a person'. Tell them, in their language, in one sentence, "
                             "that you are connecting a teammate now and to stay on the line.]")]))
                    await self.handoff("Caller asked for a person", trigger="caller_request")

    def otp_pending(self) -> bool:
        """An OTP was sent and the caller may be reading it out: not verified, not expired, not locked."""
        from .tools.messaging import OTP_MAX_ATTEMPTS
        otp = self.otp
        return bool(otp) and not self.otp_verified and time.time() < otp["expires"] and otp["attempts"] < OTP_MAX_ATTEMPTS

    async def cap_timer(self) -> None:
        cap = config.CALL_MAX_SECONDS
        await asyncio.sleep(max(0, cap - WRAP_UP_LEAD_S))
        self.queue.send_content(types.Content(role="user", parts=[types.Part(
            text="[System: the call time limit is almost reached. In the caller's language, wrap up in one sentence and say goodbye.]")]))
        await asyncio.sleep(min(WRAP_UP_LEAD_S, cap))
        self.end_reason = "time_cap"

    # ------------------------------------------------------------------ Gemini -> browser
    async def downstream(self, user_id: str, session_id: str, run_config: RunConfig) -> None:
        async for ev in self.runner.run_live(user_id=user_id, session_id=session_id,
                                         live_request_queue=self.queue, run_config=run_config):
            now = time.monotonic()
            if ev.error_code:
                log.error("[%s] live error %s: %s", self.call_id, ev.error_code, ev.error_message)
                await self._send({"type": "error", "message": f"{ev.error_code}: {ev.error_message}"})

            if ev.input_transcription and ev.input_transcription.text:
                await self.on_customer_text(ev.input_transcription.text, final=bool(ev.input_transcription.finished or not ev.partial))

            if ev.content and ev.content.parts:
                for p in ev.content.parts:
                    if p.inline_data and p.inline_data.data and (p.inline_data.mime_type or "").startswith("audio"):
                        if self.agent_turn is None:
                            self.start_agent_turn(now, audio=True)
                        elif self.agent_turn["latency_ms"] is None and not self.agent_turn["had_audio"]:
                            self.agent_turn["latency_ms"] = self._latency(now)
                        self.agent_turn["had_audio"] = True
                        self.out_audio_bytes += len(p.inline_data.data)
                        await self._agent_audio(p.inline_data.data)

            if ev.output_transcription and ev.output_transcription.text:
                if self.agent_turn is None:
                    self.start_agent_turn(now, audio=False)
                t = self.agent_turn
                if ev.output_transcription.finished or not ev.partial:
                    t["text"] = ev.output_transcription.text
                else:
                    t["text"] += ev.output_transcription.text
                if not self.ai_muted:
                    await self._send({"type": "caption", "turn_id": t["turn_id"], "role": "agent",
                                      "text": self.mask(t["text"]), "partial": True, "lang": self.lang})

            if ev.interrupted:
                if self.agent_turn is not None:
                    if self.rec and not self.ai_muted:
                        self.rec.cut_playback(now)  # the caller's player is flushed here
                    self.interruptions += 0 if self.ai_muted else 1
                    if not self.ai_muted:
                        await self._send({"type": "interrupted", "turn_id": self.agent_turn["turn_id"]})
                    await self.finish_agent_turn(now, interrupted=True)

            if ev.turn_complete and self.agent_turn is not None:
                await self.finish_agent_turn(now, interrupted=False)

            if ev.usage_metadata and ev.usage_metadata is not self._last_usage:
                self._last_usage = ev.usage_metadata
                self.add_usage(ev.usage_metadata)

    def _latency(self, now: float) -> int | None:
        # Only count when the caller spoke after the previous AI turn (not the opening line).
        if self.speech_end_at and self.speech_end_at > self.last_agent_end_at:
            return max(0, int((now - self.speech_end_at) * 1000))
        return None

    def start_agent_turn(self, now: float, audio: bool) -> None:
        if audio and not self.greeting_logged and self.t_start is not None:
            self.greeting_logged = True
            log.info("[%s] greeting first audio %d ms after start (%d ms after socket open)", self.call_id,
                     (now - self.t_start) * 1000, (now - self.t_open) * 1000)
        self.agent_turn = {"turn_id": self._next_turn(), "text": "", "started": now, "had_audio": audio,
                           "latency_ms": self._latency(now) if audio else None}

    async def finish_agent_turn(self, now: float, interrupted: bool) -> None:
        t, self.agent_turn = self.agent_turn, None
        self.last_agent_end_at = now
        self._flush_injects()
        if t is None:
            return
        if self.ai_muted:  # the caller never heard this turn
            log.info("[%s] %s AI (muted, not heard): %s", self.call_id, t["turn_id"], t["text"].strip()[:120])
            return
        if self._mute_after_seq is not None and not interrupted and int(t["turn_id"][1:]) > self._mute_after_seq:
            self._mute_after_seq = None
            self._spawn(self._mute_soon())
        text = self.mask(t["text"].strip())
        if t["latency_ms"] is not None:
            self.latencies.append(t["latency_ms"])
        await self._send({"type": "caption", "turn_id": t["turn_id"], "role": "agent", "text": text, "partial": False, "lang": self.lang})
        if not interrupted:
            await self._send({"type": "turn_complete", "turn_id": t["turn_id"], "latency_ms": t["latency_ms"]})
        log.info("[%s] %s AI%s (%s ms): %s", self.call_id, t["turn_id"], " [interrupted]" if interrupted else "",
                 t["latency_ms"] if t["latency_ms"] is not None else "-", text)
        self.transcript_chars += len(t["text"])
        turn = {"turn_id": t["turn_id"], "role": "agent", "text": text, "latency_ms": t["latency_ms"],
                "interrupted": interrupted, "ts": int(time.time() * 1000), "offset_ms": self._offset(t["started"])}
        self.turns.append(turn)
        self._console({"type": "transcript", **turn, "lang": self.lang, "partial": False})
        if self.call_id in hub.calls:
            hub.calls[self.call_id]["median_latency_ms"] = int(statistics.median(self.latencies)) if self.latencies else None
        if text:
            self._spawn(self.translate(turn))

    async def on_customer_text(self, text: str, final: bool) -> None:
        if self.customer_partial is None:
            now = time.monotonic()
            sp = self._caller_speech_t
            self.customer_partial = {"turn_id": self._next_turn(), "text": "",
                                     "t0": sp if sp is not None and 0 <= now - sp < 30 else now}
        cp = self.customer_partial
        cp["text"] = text if final else cp["text"] + text
        masked = self.mask(cp["text"].strip())
        await self._send({"type": "caption", "turn_id": cp["turn_id"], "role": "customer", "text": masked, "partial": not final})
        if not final:
            return
        self.customer_partial = None
        self.transcript_chars += len(cp["text"])
        log.info("[%s] %s CALLER: %s", self.call_id, cp["turn_id"], masked)
        turn = {"turn_id": cp["turn_id"], "role": "customer", "text": masked, "ts": int(time.time() * 1000),
                "offset_ms": self._offset(cp["t0"])}
        self.turns.append(turn)
        self._console({"type": "transcript", **turn, "partial": False})
        self._spawn(triggers.on_caller_text(self, cp["text"]))
        self._spawn(self._translate_then_suggest(turn))

    async def _translate_then_suggest(self, turn: dict[str, Any]) -> None:
        await self.translate(turn, update_language=True)
        await self.suggest_next()

    async def translate(self, turn: dict[str, Any], update_language: bool = False) -> None:
        lang, en, ti, to, mood = await flash.translate_turn(turn["text"])
        if turn["role"] == "customer" and mood:
            await triggers.on_caller_mood(self, mood, en)
        self.flash_tok_in += ti
        self.flash_tok_out += to
        turn["lang"], turn["text_en"] = lang, en
        self._console({"type": "transcript", **turn, "partial": False})
        if update_language and lang not in ("other",) and lang != self.lang:
            self.lang = lang
            await self._send({"type": "language", "lang": lang, "label": flash.LANG_LABELS.get(lang, lang)})
        if turn["role"] == "customer" and self.call_id in hub.calls and hub.calls[self.call_id].get("lang") != self.main_lang():
            hub.calls[self.call_id]["lang"] = self.main_lang()
            hub.publish({"type": "call_updated", "call": hub.calls[self.call_id]})
