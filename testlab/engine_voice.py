"""Voice engine (CLAUDE.md FR7): a second Gemini Live session plays the persona and talks to Saathi's real
voice pipeline (LiveCall: Live session, endpointing, triggers, tools in dry-run, approvals) over audio.

Audio is paced in real time both ways (40 ms frames, silence in between) so both sides' turn detection
works as on a phone call. Two Live sessions per persona: run sparingly (~$0.2-0.4 each at list prices).
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from array import array
from typing import Any, Callable

from google.genai import types

from app import config, flash

from .common import approver_bot, call_log, cleanup, sandbox_call, sms_code

log = logging.getLogger("saathi.testlab")

FRAME_S = 0.04
FRAME_16K = int(16000 * FRAME_S) * 2  # bytes of PCM16 mono per frame
MAX_S = float(__import__("os").getenv("TESTLAB_VOICE_MAX_S", "100"))

_PERSONA_SYS = """You are role-playing a CUSTOMER who phoned NutriPunch (an Indian nutrition brand). The other voice is
NutriPunch's AI support agent. Stay in character the whole call:
{brief}
Speak like a real caller on a phone: short, natural sentences in your language. Wait for the agent to greet you
first. Never say you are an AI. When your issue is solved, or the agent says a teammate will join, say a short
goodbye that ends with the word "bye"."""


def down_24k_to_16k(pcm: bytes) -> bytes:
    a = array("h")
    a.frombytes(pcm[: len(pcm) // 2 * 2])
    n = len(a)
    out = array("h", bytes(2 * (n * 2 // 3)))
    for i in range(len(out)):
        pos = i * 1.5
        j = int(pos)
        s0 = a[j]
        s1 = a[j + 1] if j + 1 < n else s0
        out[i] = int(s0 + (s1 - s0) * (pos - j))
    return out.tobytes()


class PipeWS:
    """The customer's 'browser socket' for LiveCall, wired to the persona instead of a browser."""

    def __init__(self) -> None:
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.to_persona = bytearray()  # Saathi's audio, 16 kHz, waiting to be 'heard'
        self.closed = asyncio.Event()

    async def receive(self) -> dict[str, Any]:
        return await self.inbox.get()

    async def send_bytes(self, data: bytes) -> None:
        self.to_persona.extend(down_24k_to_16k(data))

    async def send_text(self, text: str) -> None:
        m = json.loads(text)
        if m.get("type") == "interrupted":
            self.to_persona.clear()  # the caller's 'phone' stops playing Saathi
        elif m.get("type") == "call_ended":
            self.closed.set()

    async def close(self) -> None:
        self.closed.set()


async def run(persona: dict[str, Any], sop_overrides: dict[str, dict[str, Any]] | None = None,
              on_call: Callable[[str], Any] | None = None) -> dict[str, Any]:
    t0 = time.monotonic()
    pipe = PipeWS()
    c = await sandbox_call(persona, pipe, sop_overrides)
    if on_call:
        on_call(c.call_id)  # the console can open /ws/listen/{call_id} to hear the test call live
    persona_buf = bytearray()          # persona audio (16 kHz) waiting to reach Saathi
    persona_text: list[str] = []       # persona's own words (output transcription)
    tok = {"in_audio": 0, "in_text": 0, "out_audio": 0, "out_text": 0}
    stop = asyncio.Event()
    error: str | None = None

    call_task = asyncio.create_task(c.run())
    bot = asyncio.create_task(approver_bot(c, stop))
    cfg = types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        system_instruction=_PERSONA_SYS.format(brief=persona["brief"]),
        speech_config=types.SpeechConfig(voice_config=types.VoiceConfig(
            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=persona.get("voice", "Puck")))),
        output_audio_transcription=types.AudioTranscriptionConfig(),
    )

    async def pace(src: bytearray, send) -> None:
        nxt = time.monotonic()
        while not stop.is_set():
            frame = bytes(src[:FRAME_16K])
            del src[:FRAME_16K]
            await send(frame + b"\0" * (FRAME_16K - len(frame)))
            nxt += FRAME_S
            await asyncio.sleep(max(0.0, nxt - time.monotonic()))

    try:
        async with flash.client(None).aio.live.connect(model=config.LIVE_MODEL, config=cfg) as session:
            async def to_saathi(frame: bytes) -> None:
                await pipe.inbox.put({"type": "websocket.receive", "bytes": frame})

            async def to_persona(frame: bytes) -> None:
                await session.send_realtime_input(audio=types.Blob(data=frame, mime_type="audio/pcm;rate=16000"))

            async def persona_rx() -> None:
                while not stop.is_set():
                    async for msg in session.receive():
                        sc = msg.server_content
                        if sc and sc.model_turn:
                            for p in sc.model_turn.parts or []:
                                if p.inline_data and p.inline_data.data:
                                    persona_buf.extend(down_24k_to_16k(p.inline_data.data))
                        if sc and sc.interrupted:
                            persona_buf.clear()
                        if sc and sc.output_transcription and sc.output_transcription.text:
                            persona_text.append(sc.output_transcription.text)
                        u = msg.usage_metadata
                        if u:
                            for d in u.prompt_tokens_details or []:
                                tok["in_audio" if str(d.modality).endswith("AUDIO") else "in_text"] += d.token_count or 0
                            for d in u.response_tokens_details or []:
                                tok["out_audio" if str(d.modality).endswith("AUDIO") else "out_text"] += d.token_count or 0

            async def sms_watch() -> None:
                told: set[str] = set()
                while not stop.is_set():
                    code = sms_code(c)
                    if code and code not in told:
                        told.add(code)
                        await session.send_client_content(turns=types.Content(role="user", parts=[types.Part(
                            text=f"(Your phone just got an SMS: 'NutriPunch verification code {code}'. If the agent asks "
                                 f"for the code, read it out digit by digit.)")]), turn_complete=False)
                    await asyncio.sleep(0.3)

            tasks = [asyncio.create_task(x) for x in (pace(persona_buf, to_saathi), pace(pipe.to_persona, to_persona),
                                                      persona_rx(), sms_watch())]
            bye_at = None
            muted_at = None
            while time.monotonic() - t0 < MAX_S and not pipe.closed.is_set() and not call_task.done():
                said = " ".join(persona_text[-6:]).lower()
                if bye_at is None and any(w in said for w in ("bye", "alvida", "poittu varen")):
                    bye_at = time.monotonic()
                if c.ai_muted and muted_at is None:
                    muted_at = time.monotonic()
                if (bye_at and time.monotonic() - bye_at > 3 and not pipe.to_persona) or \
                   (muted_at and time.monotonic() - muted_at > 3):
                    break
                await asyncio.sleep(0.25)
            await pipe.inbox.put({"type": "websocket.receive", "text": json.dumps({"type": "end"})})
            try:
                await asyncio.wait_for(call_task, timeout=15)
            except asyncio.TimeoutError:
                call_task.cancel()
            stop.set()
            for t in tasks:
                t.cancel()
    except Exception as e:
        error = f"{type(e).__name__}: {str(e)[:200]}"
        log.exception("voice test %s failed", persona["id"])
        call_task.cancel()
    finally:
        stop.set()
        bot.cancel()
        cleanup(c)
    persona_usd = (tok["in_audio"] * config.LIVE_USD_PER_MTOK_IN_AUDIO + tok["in_text"] * config.LIVE_USD_PER_MTOK_IN_TEXT
                   + tok["out_audio"] * config.LIVE_USD_PER_MTOK_OUT_AUDIO + tok["out_text"] * config.LIVE_USD_PER_MTOK_OUT_TEXT) / 1e6
    out = call_log(c, "voice", time.monotonic() - t0, extra_cost=persona_usd)
    out["persona_cost_usd"] = round(persona_usd, 4)
    if error:
        out["error"] = error
    return out
