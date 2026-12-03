"""Gemini Flash helpers: per-turn language tag + English translation (regional, global fallback).
Summaries / scoring / SOP drafts are added on later days."""
from __future__ import annotations

import asyncio
import json
import logging
from functools import lru_cache

from google import genai
from google.genai import types

from . import config

log = logging.getLogger("saathi.flash")

def cost_usd(tok_in: int, tok_out: int) -> float:
    """Gemini Flash cost for a number of input/output (incl. thinking) tokens."""
    return (tok_in * config.FLASH_USD_PER_MTOK_IN + tok_out * config.FLASH_USD_PER_MTOK_OUT) / 1e6


LANG_LABELS = {"hinglish": "Hinglish", "hindi": "Hindi", "tamil-english": "Tamil-English", "tamil": "Tamil",
               "telugu": "Telugu", "marathi": "Marathi", "bengali": "Bengali", "english": "English", "other": "Other"}

_SYS = (
    "You label one turn of an Indian customer-support phone call. Return JSON only: "
    '{"lang": one of "hinglish","hindi","tamil-english","tamil","telugu","marathi","bengali","english","other", '
    '"en": English translation, '
    '"mood": the speaker\'s mood, one of "positive","neutral","negative" (negative = angry, frustrated, upset)}. '
    "hinglish = Hindi/English mix (any script). tamil-english = Tamil/English mix (Tanglish). Telugu, Marathi, "
    "Bengali (in any script, with English words mixed in) get their own label; Marathi is not Hindi. "
    "If the text is already English, en is the same text. Keep names, numbers, order ids, pincodes exact."
)


@lru_cache
def client(location: str | None = None) -> genai.Client:
    # Regional: no SDK retries (its backoff on 429 took 6-11 s) so we fail over to 'global' at once.
    regional = location is None
    http = types.HttpOptions(
        timeout=3000 if regional else 6000,
        retry_options=types.HttpRetryOptions(attempts=1 if regional else 2, initial_delay=0.3, max_delay=1.0),
    )
    if config.USE_VERTEX and location:
        return genai.Client(vertexai=True, project=config.PROJECT, location=location, http_options=http)
    return genai.Client(http_options=http)


async def generate(model: str, contents, cfg: types.GenerateContentConfig):
    """Regional endpoint first (lowest latency); on 429 quota errors fall back to Vertex 'global'."""
    attempts = [None, "global"] if config.USE_VERTEX else [None]
    last: Exception | None = None
    for i, loc in enumerate(attempts):
        try:
            return await client(loc).aio.models.generate_content(model=model, contents=contents, config=cfg)
        except Exception as e:
            last = e
            retryable = any(k in str(e) for k in ("429", "RESOURCE_EXHAUSTED", "503", "504", "UNAVAILABLE", "imeout", "DEADLINE"))
            if not retryable or i == len(attempts) - 1:
                raise
            log.info("flash %s on %s -> falling back to global", type(e).__name__, "regional" if loc is None else loc)
    raise last  # type: ignore[misc]


_SUMMARY_SYS = """Summarise this NutriPunch support call for the call log in 1-2 plain English sentences: what the
customer wanted, what was done (tools/actions, amounts), and whether Saathi (the AI agent) or a teammate resolved it. No phone
numbers or codes. Return JSON only: {"summary": "..."}"""


async def summarize_call(lines: list[str]) -> tuple[str, int, int]:
    """-> (summary, tokens in, tokens out). Never raises."""
    if not lines:
        return "", 0, 0
    try:
        r = await asyncio.wait_for(generate(config.FLASH_MODEL, "\n".join(lines[-60:]), types.GenerateContentConfig(
            system_instruction=_SUMMARY_SYS, response_mime_type="application/json", temperature=0,
            thinking_config=types.ThinkingConfig(thinking_budget=0))), timeout=15)
        u = r.usage_metadata
        return (json.loads(r.text).get("summary", "")[:600], (u.prompt_token_count or 0) if u else 0,
                (u.candidates_token_count or 0) if u else 0)
    except Exception as e:
        log.warning("call summary failed: %s", repr(e)[:160])
        return "", 0, 0


async def translate_turn(text: str) -> tuple[str, str, int, int, str]:
    """-> (lang, English, tokens in, tokens out, mood). Never raises."""
    try:
        r = await asyncio.wait_for(generate(
            config.TRANSLATE_MODEL,
            text,
            types.GenerateContentConfig(
                system_instruction=_SYS, response_mime_type="application/json", temperature=0,
                thinking_config=types.ThinkingConfig(thinking_budget=0),
            ),
        ), timeout=8)
        data = json.loads(r.text)
        u = r.usage_metadata
        return (data.get("lang", "other"), data.get("en", text),
                (u.prompt_token_count or 0) if u else 0,
                ((u.candidates_token_count or 0) + (u.thoughts_token_count or 0)) if u else 0,
                data.get("mood", "neutral"))
    except Exception as e:  # translation must never break the call
        log.warning("translate failed: %s", repr(e)[:200])
        return "other", text, 0, 0, ""
