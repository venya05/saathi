"""Caller memory: recall at call start, remember at call end (CLAUDE.md FR1, deck item 2).

Two backends, same interface:
  - Memory Bank (Agent Runtime) when AGENT_ENGINE_ID is set: ADK's VertexAiMemoryBankService. Memory Bank's
    own model extracts and consolidates facts; we read them back by similarity search. At call end the call's
    session is also archived to Agent Runtime Sessions (one write after the call, so no latency during it).
  - Local fallback (no engine): Gemini Flash extracts facts into Firestore `memories/{customer_id}`. Used for
    development and if Memory Bank is unreachable, so the demo never depends on one service.

Scope: app "saathi", user = customer id. Only masked transcript text is sent (OTPs and phone numbers are
masked in turns already); the extraction prompt forbids payment details and codes.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from datetime import datetime
from typing import Any

from google.genai import types

from . import config, flash, store

log = logging.getLogger("saathi.memory")

APP = "saathi"
MAX_FACTS = 10
RECALL_TIMEOUT_S = 1.5
QUERY = "customer preferences, past problems and how they were solved, promises made, subscription decisions"

_EXTRACT_SYS = """You keep short memory notes about a customer of NutriPunch (an Indian nutrition brand) for its AI
phone agent, so the next call feels personal. You get the existing notes and a new call transcript (English).
Return the UPDATED list of notes: keep what is still true, update what changed, add new durable facts. Each note is
one short sentence with a date if useful, e.g. "Prefers Tamil-English", "Skipped Plant Protein for 2 months on
3 Dec (too much stock)", "Moved to Indiranagar, Bengaluru (Nov 2026)", "Got a replacement for a crushed bar box;
was promised a callback". Only facts useful in a future call: preferences, recurring issues, decisions, promises,
upsell declines. Never store OTPs, phone numbers, card or UPI details, or anything about other people.
At most 10 notes, newest first. Return JSON only: {"notes": ["..."]}"""


def backend() -> str:
    return "memory_bank" if config.AGENT_ENGINE_ID else "local"


def _transcript(call: Any) -> list[tuple[str, str]]:
    out = []
    for t in call.turns:
        if t["role"] not in ("customer", "agent", "human") or not t.get("text"):
            continue
        who = {"customer": "Customer", "agent": "Saathi", "human": "Teammate"}[t["role"]]
        out.append((who, t.get("text_en") or t["text"]))
    return out


# ---------------------------------------------------------------- Memory Bank (Agent Runtime)
_bank = None
_sessions = None


def _bank_svc():
    global _bank
    if _bank is None:
        from google.adk.memory import VertexAiMemoryBankService
        _bank = VertexAiMemoryBankService(project=config.PROJECT, location=config.AGENT_ENGINE_LOCATION,
                                          agent_engine_id=config.AGENT_ENGINE_ID)
    return _bank


def _session_svc():
    global _sessions
    if _sessions is None:
        from google.adk.sessions import VertexAiSessionService
        _sessions = VertexAiSessionService(project=config.PROJECT, location=config.AGENT_ENGINE_LOCATION,
                                           agent_engine_id=config.AGENT_ENGINE_ID)
    return _sessions


def _events(call: Any) -> list[Any]:
    from google.adk.events import Event
    return [Event(author="user" if who == "Customer" else "saathi", invocation_id=call.call_id,
                  content=types.Content(role="user" if who == "Customer" else "model",
                                        parts=[types.Part(text=f"{who}: {text}" if who == "Teammate" else text)]))
            for who, text in _transcript(call)]


def _day(ts: Any) -> str:
    """Memory timestamp -> "6 Dec" ("" if unknown)."""
    if not ts:
        return ""
    try:
        d = ts if isinstance(ts, datetime) else datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        return f"{d.day} {d.strftime('%b')}"
    except ValueError:
        return ""


async def _bank_recall(customer_id: str) -> list[str]:
    """Memory Bank facts, newest first, each prefixed with its date: "(6 Dec) I paused my subscription..."."""
    r = await _bank_svc().search_memory(app_name=APP, user_id=customer_id, query=QUERY)
    mems = sorted(r.memories, key=lambda m: str(m.timestamp or ""), reverse=True)
    out = []
    for m in mems:
        day = _day(m.timestamp)
        out += [f"({day}) {p.text}" if day else p.text for p in (m.content.parts or []) if p.text]
    return out[:MAX_FACTS]


async def _bank_remember(call: Any) -> None:
    events = _events(call)
    if not events:
        return
    # Memory Bank's model extracts + consolidates (~5 s; this runs after the call, so nobody waits). With
    # wait_for_completion False the generation never ran in testing (3 Dec), so wait for it.
    await _bank_svc().add_events_to_memory(app_name=APP, user_id=call.customer_id, events=events,
                                           custom_metadata={"ttl": f"{30 * 86400}s", "wait_for_completion": True})
    await _archive_session(call, events)


async def _archive_session(call: Any, events: list[Any]) -> None:
    """Agent Runtime Sessions: the finished call's conversation, written once after the call."""
    svc = _session_svc()
    s = await svc.create_session(app_name=APP, user_id=call.customer_id,
                                 state={"call_id": call.call_id, "lang": call.main_lang(), "reason": call.reason() or ""})
    for ev in events:
        await svc.append_event(s, ev)
    log.info("[%s] session archived to Agent Runtime Sessions (%s, %d events)", call.call_id, s.id, len(events))


# ---------------------------------------------------------------- local fallback (Firestore + Flash)
async def _local_recall(customer_id: str) -> list[str]:
    doc = await store.get_doc("memories", customer_id)
    return (doc or {}).get("notes", [])[:MAX_FACTS]


async def _local_remember(call: Any) -> None:
    lines = _transcript(call)
    if not lines:
        return
    old = await _local_recall(call.customer_id)
    prompt = "\n".join(["Existing notes:", *([f"- {n}" for n in old] or ["(none)"]),
                        f"New call on {time.strftime('%d %b %Y')} (language: {call.main_lang()}, outcome: {call.reason() or 'n/a'}):",
                        *[f"{w}: {t}" for w, t in lines[-40:]]])
    r = await flash.generate(config.FLASH_MODEL, prompt, types.GenerateContentConfig(
        system_instruction=_EXTRACT_SYS, response_mime_type="application/json", temperature=0,
        thinking_config=types.ThinkingConfig(thinking_budget=0)))
    if r.usage_metadata:
        call.flash_tok_in += r.usage_metadata.prompt_token_count or 0
        call.flash_tok_out += r.usage_metadata.candidates_token_count or 0
    notes = [str(n).strip() for n in json.loads(r.text).get("notes", []) if str(n).strip()][:MAX_FACTS]
    await store.set_doc("memories", call.customer_id, {"customer_id": call.customer_id, "notes": notes,
                                                       "updated_at": int(time.time() * 1000), "last_call": call.call_id})


# ---------------------------------------------------------------- memory strip (console)
STRIP_MAX = 3
STRIP_MAX_CHARS = 48
OPEN = ("placed", "packed", "shipped")
_FIRST_PERSON = re.compile(r"\b(i|i'm|i've|i'd|me|my|mine|myself|we|our|us|mera|meri|mere|main|mujhe|maine|hum|"
                           r"humara|hamara|naan|enakku|ennoda)\b", re.I)
_ORDER_REF = re.compile(r"#\s?(\w+)")
_STATUS_WORDS = ("placed", "packed", "shipped", "delivered", "cancelled", "refunded", "returned")

_STRIP_SYS = """You write the memory strip on a support agent's screen: at most 3 very short notes about the caller
from earlier calls. You get the remembered facts (newest first, some with dates) and the CURRENT customer record.
Rules:
- Third person, no name, no pronoun: start with a verb or "Prefers", e.g. "Prefers Hinglish", "Paused subscription
  on 6 Dec", "Moved to Indiranagar", "Got a replacement shaker in Nov". At most 6 words each.
- Newest first. Keep a date ("on 6 Dec") when the fact has one.
- The current record always wins: drop any fact it contradicts (e.g. an address, order status or subscription state
  that is different now). Drop facts that are only greetings or small talk.
- Never include OTPs, phone numbers, card or UPI details.
Return JSON only: {"items": ["..."]}"""


def _lang_label(code: str) -> str:
    return flash.LANG_LABELS.get(code, code.replace("-", " ").title() if code else "English")


def record_items(pre: dict[str, Any]) -> list[str]:
    """Strip items from the current record only (no memories yet, or the clean-up failed)."""
    c, orders, subs = pre["customer"], pre.get("orders") or [], pre.get("subscriptions") or []
    items = [f"Prefers {_lang_label(c.get('preferred_language', ''))}"]
    items += [f"Order #{o['id']} {o['status']}" for o in orders if o.get("status") in OPEN][:1]
    active = [s for s in subs if s.get("status") == "active"]
    paused = [s for s in subs if s.get("status") == "paused"]
    if active:
        items.append(f"{len(active)} active subscription{'s' if len(active) > 1 else ''}")
    elif paused:
        items.append("Subscription paused")
    return items[:STRIP_MAX]


def _contradicts(item: str, pre: dict[str, Any]) -> bool:
    """Cheap code check on top of the model's: order ids and states, cancelled subscriptions."""
    low = item.casefold()
    orders = {str(o["id"]): o for o in pre.get("orders") or []}
    for ref in _ORDER_REF.findall(item):
        o = orders.get(ref)
        if o is None:
            return True  # not this caller's order
        said = [w for w in _STATUS_WORDS if w in low]
        if said and o.get("status") not in said:
            return True
    subs = pre.get("subscriptions") or []
    if "cancel" in low and "subscription" in low and subs and not any(s.get("status") == "cancelled" for s in subs):
        return True
    return False


def clean_items(items: list[Any], pre: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for it in items:
        t = re.sub(r"^\(\d{1,2} \w{3}\)\s*", "", str(it)).strip().rstrip(".").strip()
        if not t or len(t) > STRIP_MAX_CHARS or _FIRST_PERSON.search(t) or _contradicts(t, pre):
            continue
        t = t[0].upper() + t[1:]
        if t.casefold() not in {x.casefold() for x in out}:
            out.append(t)
    return out[:STRIP_MAX]


def _pad(items: list[str], pre: dict[str, Any]) -> list[str]:
    """Fill up to 3 with current-record facts the memories don't already cover."""
    out = list(items)
    for r in record_items(pre):
        if len(out) >= STRIP_MAX:
            break
        if r.startswith("Prefers") and any(x.startswith("Prefers") for x in out):
            continue
        if r.casefold() not in {x.casefold() for x in out}:
            out.append(r)
    return out


def _record_text(pre: dict[str, Any]) -> str:
    c = pre["customer"]
    lines = [f"Preferred language: {_lang_label(c.get('preferred_language', ''))}"]
    lines += [f"Order #{o['id']}: {o['status']}, address {o.get('address', '?')}" for o in pre.get("orders") or []]
    lines += [f"Subscription {s['id']}: {s.get('status')}, next charge {s.get('next_charge', '?')}"
              for s in pre.get("subscriptions") or []]
    return "\n".join(lines)


async def strip_items(memories: list[str], pre: dict[str, Any], call: Any = None) -> list[str]:
    """Memory strip: <= 3 short third-person items, newest first, never contradicting the current record.
    Never raises; falls back to record-only items."""
    if not memories:
        return record_items(pre)
    try:
        prompt = "Remembered facts (newest first):\n" + "\n".join(f"- {m}" for m in memories) + \
                 "\n\nCurrent record:\n" + _record_text(pre)
        r = await asyncio.wait_for(flash.generate(config.FLASH_MODEL, prompt, types.GenerateContentConfig(
            system_instruction=_STRIP_SYS, response_mime_type="application/json", temperature=0,
            thinking_config=types.ThinkingConfig(thinking_budget=0))), timeout=5)
        if call is not None and r.usage_metadata:
            call.flash_tok_in += r.usage_metadata.prompt_token_count or 0
            call.flash_tok_out += r.usage_metadata.candidates_token_count or 0
        items = clean_items(json.loads(r.text).get("items", []), pre)
    except Exception as e:
        log.warning("memory strip clean-up failed: %s", repr(e)[:160])
        items = []
    return _pad(items, pre)


# ---------------------------------------------------------------- public
# Stable source codes sent to the console (`source_code`), with their display labels (`source`).
SOURCE_LABELS = {"memory_bank": "Memory Bank", "local": "memory (local)", "customer_record": "customer record"}


async def recall(customer_id: str) -> tuple[list[str], str]:
    """-> (memories, source code: "memory_bank" | "local"; "customer_record" when nothing could be recalled).
    Never raises; never takes > RECALL_TIMEOUT_S."""
    src = backend()
    try:
        fn = _bank_recall if src == "memory_bank" else _local_recall
        return await asyncio.wait_for(fn(customer_id), timeout=RECALL_TIMEOUT_S), src
    except Exception as e:
        log.warning("recall %s failed (%s): %s", customer_id, src, repr(e)[:160])
        if src == "memory_bank":  # fall back so the call still feels personal
            try:
                return await asyncio.wait_for(_local_recall(customer_id), timeout=0.8), "local"
            except Exception:
                pass
        return [], "customer_record"


async def remember(call: Any) -> None:
    """After a call: write what's worth remembering. Never raises."""
    if getattr(call, "testlab", False) or not getattr(call, "customer_id", None) or not call.turns:
        return
    t = time.monotonic()
    try:
        if backend() == "memory_bank":
            try:
                await _bank_remember(call)
            except Exception as e:
                log.warning("[%s] Memory Bank write failed, using local memory: %s", call.call_id, repr(e)[:160])
                await _local_remember(call)
        else:
            await _local_remember(call)
        log.info("[%s] memories written (%s) in %d ms", call.call_id, backend(), (time.monotonic() - t) * 1000)
    except Exception as e:
        log.warning("[%s] memory write failed: %s", call.call_id, repr(e)[:160])
