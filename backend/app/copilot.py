"""Copilot: a human takes over a live call, Gemini Flash briefs them and suggests replies, then the
human hands the call back to Saathi in the same Live session.

Flow (docs/API.md §2, §3):
  handoff (tool in Copilot mode / handoff_to_human / caller asks / trigger) -> phase "waiting":
      Saathi tells the caller a teammate is coming, then goes quiet (her audio is muted).
  take_over (console) -> phase "active": the human talks through /ws/listen/{call_id}.
  run_prepared -> the human runs the action Saathi prepared (e.g. refund ₹4,000).
  hand_back(note) -> Saathi resumes with a note of what the human said and decided.
If nobody takes over within COPILOT_NO_HUMAN_S, Saathi comes back and offers a callback.
"""
from __future__ import annotations

import io
import json
import logging
import wave
from array import array
from typing import Any

from google.genai import types

from . import config, flash, store

log = logging.getLogger("saathi.copilot")

_BRIEF_SYS = """You brief a NutriPunch customer-support teammate who is taking over a live phone call from
Saathi, the AI voice agent. Be concrete and short. Return JSON only:
{"summary": "2 short sentences in English: who the caller is, what they want, what Saathi already did, why a human is needed",
 "suggested_reply": "the next thing the teammate should say to the caller, in the caller's language and style (Hinglish / Tamil-English written in Latin script, or English/Hindi), 1-2 sentences, warm and specific",
 "suggested_reply_en": "the same reply in English",
 "suggested_policy": "the single most relevant policy id from the list, or null"}
A "prepared action" is NOT done yet: the teammate decides whether to run it. Never say or imply it is already
done; the suggested reply should move the decision forward (e.g. confirm details, then say you are approving it).
Never suggest asking for card numbers, UPI PINs or OTPs."""

_TRANSCRIBE_SYS = """Transcribe what the customer-support agent says in this audio, exactly. They may speak Hindi,
Tamil, Telugu, Marathi, Bengali, English or a mix: write Indian-language words in Latin script as spoken
(Hinglish / Tamil-English). Return JSON only:
{"lang": "hinglish|hindi|tamil-english|tamil|telugu|marathi|bengali|english|other", "text": "...", "en": "English translation"}.
If there is no speech, return {"lang": "other", "text": "", "en": ""}."""


def transcript_lines(call: Any, since: int = 0, limit: int = 24) -> list[str]:
    who = {"customer": "Caller", "agent": "Saathi", "human": "Teammate", "system": "Note"}
    out = []
    for t in call.turns[since:][-limit:]:
        en = t.get("text_en")
        text = t["text"] + (f"  [EN: {en}]" if en and en.strip() != t["text"].strip() else "")
        out.append(f"{who.get(t['role'], t['role'])}: {text}")
    return out


async def make_brief(call: Any, trigger: str, reason: str) -> dict[str, Any]:
    """Flash brief for the Copilot panel. Falls back to the plain reason if Flash fails."""
    c = call.pre["customer"]
    tools = [f"{tc['tool']} [{tc.get('mode')}/{tc['status']}] {tc.get('summary', '')}"
             for tc in call.tool_calls.values() if tc["status"] != "running"]
    policies = await store.all_policies()
    prompt = "\n".join([
        f"Trigger: {trigger}. Reason: {reason}",
        f"Caller: {c['name']}, language {call.lang}, lifetime value Rs {c['ltv_inr']}, mood {call.mood}.",
        "Open orders: " + (", ".join(f"#{o['id']} {o['status']} Rs {o['amount_inr']}" for o in call.pre["orders"]
                                     if o["status"] != "delivered") or "none"),
        "Prepared action: " + (((call.copilot or {}).get("prepared") or {}).get("label") or "none"),
        "Tool calls so far:", *(tools or ["none"]),
        "Policies: " + "; ".join(f"{p['id']} {p['title']}" for p in policies),
        "Transcript:", *(transcript_lines(call) or ["(nothing yet)"]),
    ])
    try:
        r = await flash.generate(config.FLASH_MODEL, prompt, types.GenerateContentConfig(
            system_instruction=_BRIEF_SYS, response_mime_type="application/json", temperature=0.2,
            thinking_config=types.ThinkingConfig(thinking_budget=0)))
        _count(call, r)
        data = json.loads(r.text)
        return {"summary": data.get("summary") or reason, "suggested_reply": data.get("suggested_reply") or "",
                "suggested_reply_en": data.get("suggested_reply_en") or "",
                "suggested_policy": data.get("suggested_policy") or None}
    except Exception as e:
        log.warning("[%s] brief failed: %s", call.call_id, repr(e)[:160])
        return {"summary": reason, "suggested_reply": "", "suggested_reply_en": "", "suggested_policy": None}


async def transcribe(call: Any, pcm24k: bytes, rate: int = 24000) -> dict[str, str]:
    """The human's speech (PCM16 from the supervisor's mic, 24 kHz unless `rate`) -> {lang, text, en}."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm24k)
    try:
        r = await flash.generate(config.FLASH_MODEL, [types.Part.from_bytes(data=buf.getvalue(), mime_type="audio/wav")],
                                 types.GenerateContentConfig(system_instruction=_TRANSCRIBE_SYS, response_mime_type="application/json",
                                                             temperature=0, thinking_config=types.ThinkingConfig(thinking_budget=0)))
        _count(call, r)
        data = json.loads(r.text)
        return {"lang": data.get("lang", "other"), "text": data.get("text", ""), "en": data.get("en", "")}
    except Exception as e:
        log.warning("[%s] human transcription failed: %s", call.call_id, repr(e)[:160])
        return {"lang": "other", "text": "", "en": ""}


def hand_back_note(call: Any, note: str) -> str:
    seg = call.copilot or {}
    lines = transcript_lines(call, since=seg.get("turn_index", 0), limit=30)
    lines = [ln for ln in lines if not ln.startswith("Saathi:")]  # Saathi was muted; the caller never heard her
    actions = seg.get("actions") or []
    return (
        "[System: The NutriPunch teammate is handing the call back to you now. While they spoke, the caller could NOT "
        "hear you; ignore anything you said during that time.\n"
        "What was said while the teammate was on the call:\n" + ("\n".join(lines) or "(nothing)") + "\n"
        + ("Actions the teammate completed: " + "; ".join(actions) + "\n" if actions else "")
        + f"Teammate's decision / note: {note or '(none)'}\n"
        "Now continue in the caller's language: in one or two sentences confirm what was decided (do not repeat the "
        "teammate word for word), send a short follow-up message with send_followup if something was done, then ask if "
        "there is anything else. No upsell on this call.]"
    )


def _count(call: Any, r: Any) -> None:
    u = getattr(r, "usage_metadata", None)
    if u:
        call.flash_tok_in += u.prompt_token_count or 0
        call.flash_tok_out += (u.candidates_token_count or 0) + (u.thoughts_token_count or 0)


def up_16k_to_24k(pcm: bytes) -> bytes:
    """Linear-interpolation resample of PCM16 mono 16 kHz -> 24 kHz (for the Listen socket)."""
    a = array("h")
    a.frombytes(pcm[: len(pcm) // 2 * 2])
    n = len(a)
    if not n:
        return b""
    out = array("h", bytes(2 * (n * 3 // 2)))
    for i in range(len(out)):
        pos = i * 2 / 3
        j = int(pos)
        s0 = a[j]
        s1 = a[j + 1] if j + 1 < n else s0
        out[i] = int(s0 + (s1 - s0) * (pos - j))
    return out.tobytes()
