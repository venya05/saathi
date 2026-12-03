"""Text engine: Saathi's real agent (same instruction, tools, permission layer, triggers, approvals) runs on
Gemini Flash in text; Gemini Flash also plays the customer. Seconds per persona and about a cent, so the
SOP Manager can test every draft. It does not exercise audio, latency or interruptions (see engine_voice).
"""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Callable

from google.adk.models import Gemini
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from app import config, flash, permissions, store, triggers
from app.agent import LANG_NAMES, build_agent, render_customer_context, render_glossary, render_sop_areas
from app.live_session import TOOLS

from .common import NullWS, approver_bot, call_log, cleanup, preload, sandbox_call, sms_code

MAX_CALLER_TURNS = 8

_PERSONA_SYS = """You play a customer phone-calling NutriPunch (an Indian nutrition brand) support, talking to its AI agent.
Stay in character. Say only what the customer says next: 1-2 short spoken sentences, in the persona's
language and style (Hinglish / Tamil-English in Latin script; Hindi, Tamil, Telugu, Marathi and Bengali
in their own script or Latin, with common English words like order, OTP, delivery). Never
describe actions. Return JSON only: {"say": "...", "done": true|false}. Set done=true (with a short
goodbye in "say") once your issue is solved, or once you are told a teammate is joining."""


async def run(persona: dict[str, Any], sop_overrides: dict[str, dict[str, Any]] | None = None,
              on_call: Callable[[str], Any] | None = None) -> dict[str, Any]:
    t0 = time.monotonic()
    c = await sandbox_call(persona, NullWS(), sop_overrides)
    await preload(c)
    if on_call:
        on_call(c.call_id)
    inbox: list[str] = []
    c.inject = lambda text: inbox.append(text)  # type: ignore[method-assign]
    tok = {"in": 0, "out": 0}

    glossary, tool_names, live = await asyncio.gather(store.glossary(), permissions.available_tools(list(TOOLS)), store.live_sops())
    svc = InMemorySessionService()
    await svc.create_session(app_name="saathi_testlab", user_id=c.customer_id, session_id=c.call_id, state={
        "customer_context": render_customer_context(c.pre), "opening_language": LANG_NAMES.get(c.lang, "Hinglish"),
        "glossary": render_glossary(glossary), "sop_areas": render_sop_areas(c.sop_list(live))})
    # Flash on the global endpoint (the Mumbai Flash quota is small and shared with live translation), with retries.
    model = Gemini(model=config.FLASH_MODEL, client_kwargs={"location": "global"},
                   retry_options=types.HttpRetryOptions(attempts=4, initial_delay=1.0, max_delay=8.0))
    runner = Runner(app_name="saathi_testlab", agent=build_agent([TOOLS[n] for n in tool_names], model=model),
                    session_service=svc)

    async def saathi(text: str) -> str:
        said: list[str] = []
        async for ev in runner.run_async(user_id=c.customer_id, session_id=c.call_id,
                                         new_message=types.Content(role="user", parts=[types.Part(text=text)])):
            u = ev.usage_metadata
            if u:
                tok["in"] += u.prompt_token_count or 0
                tok["out"] += (u.candidates_token_count or 0) + (u.thoughts_token_count or 0)
            if ev.author == "saathi" and ev.content and ev.content.parts:
                said += [p.text for p in ev.content.parts if p.text and not getattr(p, "thought", False)]
        reply = " ".join(s.strip() for s in said if s.strip())
        if reply:
            c.turns.append({"turn_id": c._next_turn(), "role": "agent", "text": c.mask(reply), "ts": int(time.time() * 1000)})
        return reply

    async def caller() -> dict[str, Any]:
        lines = [f"{'Agent' if t['role'] == 'agent' else 'You'}: {t['text']}" for t in c.turns if t["role"] in ("agent", "customer")]
        code = sms_code(c)
        prompt = "\n".join([f"Persona: {persona['brief']}",
                            f"An SMS on your phone says: 'NutriPunch verification code {code}'." if code else "",
                            "Conversation so far:", *lines, "What do you say next?"])
        r = await flash.generate(config.FLASH_MODEL, prompt, types.GenerateContentConfig(
            system_instruction=_PERSONA_SYS, response_mime_type="application/json", temperature=0.4,
            thinking_config=types.ThinkingConfig(thinking_budget=0)))
        if r.usage_metadata:
            tok["in"] += r.usage_metadata.prompt_token_count or 0
            tok["out"] += r.usage_metadata.candidates_token_count or 0
        try:
            return json.loads(r.text)
        except ValueError:
            return {"say": r.text.strip()[:200], "done": False}

    stop = asyncio.Event()
    bot = asyncio.create_task(approver_bot(c, stop))
    error = None
    try:
        await saathi("[Call connected. Say the opening line now.]")
        for _ in range(MAX_CALLER_TURNS):
            # Approval results and trigger announcements reach Saathi before the caller speaks again.
            for _wait in range(20):
                if not c.pending_approvals:
                    break
                await asyncio.sleep(0.25)
            while inbox:
                await saathi("\n".join(inbox.pop(0) for _ in range(len(inbox))))
            if c.copilot and any(t["role"] == "agent" for t in c.turns[c.copilot["turn_index"]:]):
                break  # Saathi announced the teammate; a human takes it from here
            line = await caller()
            say = (line.get("say") or "").strip()
            if not say:
                break
            c.turns.append({"turn_id": c._next_turn(), "role": "customer", "text": c.mask(say), "ts": int(time.time() * 1000)})
            await triggers.on_caller_text(c, say)
            _, en, ti, to, mood = await flash.translate_turn(say)
            tok["in"] += ti
            tok["out"] += to
            if mood:
                await triggers.on_caller_mood(c, mood, en)
            if c.copilot and inbox:
                continue  # the trigger's announcement goes next instead of a normal reply
            await saathi(say)  # Saathi always answers the caller's last line (e.g. acts on "yes, skip it")
            if line.get("done"):
                for _wait in range(20):
                    if not c.pending_approvals:
                        break
                    await asyncio.sleep(0.25)
                break
        while inbox:  # last system message (e.g. an approval that landed on the final turn)
            await saathi("\n".join(inbox.pop(0) for _ in range(len(inbox))))
    except Exception as e:  # report, don't crash the run
        error = f"{type(e).__name__}: {str(e)[:200]}"
    finally:
        stop.set()
        bot.cancel()
        cleanup(c)
    out = call_log(c, "text", time.monotonic() - t0, extra_cost=flash.cost_usd(tok["in"], tok["out"]))
    out["latencies"] = []  # not meaningful in text
    if error:
        out["error"] = error
    return out
