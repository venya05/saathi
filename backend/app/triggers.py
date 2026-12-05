"""Copilot triggers (CLAUDE.md FR2): negative sentiment twice in a row, dispute words, no SOP for the intent.

Runs on every final caller turn. Dispute words are matched on the raw transcription at once (no model
call); mood comes from the Flash call that already translates the turn. Every turn publishes a
`signals` event (mood, negative streak, dispute risk, words) for the console. A trigger hands the call
to Copilot: Saathi tells the caller a teammate is joining, then goes quiet.
"""
from __future__ import annotations

import logging
import re
from typing import Any

from . import retention, store

log = logging.getLogger("saathi.triggers")

# Spoken variants (Hinglish, Hindi script, Tamil-English) for each configured dispute word.
VARIANTS: dict[str, list[str]] = {
    "chargeback": ["chargeback", "charge back", "charge-back", "चार्जबैक", "चार्ज बैक"],
    "bank complaint": ["bank complaint", "complaint to my bank", "complaint to the bank", "bank mein complaint",
                       "bank me complaint", "bank ko complaint", "bank-la complaint", "बैंक में शिकायत",
                       "बैंक में कंप्लेंट", "बैंक को कंप्लेंट", "dispute the payment", "dispute the transaction"],
    "consumer court": ["consumer court", "consumer case", "उपभोक्ता अदालत", "कंज्यूमर कोर्ट", "consumer court-la"],
    "consumer forum": ["consumer forum", "उपभोक्ता फोरम", "कंज्यूमर फोरम", "consumer helpline", "national consumer helpline"],
    "police complaint": ["police complaint", "police mein complaint", "police me complaint", "पुलिस में शिकायत",
                         "पुलिस कंप्लेंट"],
}

ANNOUNCE = ("[System: {why} Tell the caller now, in their language, in one or two calm sentences, that you are "
            "bringing in a NutriPunch teammate who will help them right away, and ask them to stay on the line. "
            "Do not argue, do not make offers, do not promise an outcome.]")


def find_dispute_words(texts: list[str], configured: list[str]) -> list[str]:
    hay = " ".join(t for t in texts if t).lower()
    found = []
    for word in configured:
        for v in VARIANTS.get(word, []) + [word]:
            v = v.lower()
            pattern = r"(?<![a-z])" + re.escape(v) + r"(?![a-z])" if v.isascii() else re.escape(v)
            if re.search(pattern, hay):
                found.append(word)
                break
    return found


def dispute_risk(call: Any) -> str:
    if call.dispute_words:
        return "high"
    if call.negative_streak >= 1:
        return "medium"
    return "low"


def publish_signals(call: Any) -> None:
    call._console({"type": "signals", "mood": call.mood, "negative_streak": call.negative_streak,
                   "dispute_risk": dispute_risk(call), "dispute_words": list(call.dispute_words)})
    call.publish_summary()


def _in_copilot(call: Any) -> bool:
    return bool(call.copilot and call.copilot["phase"] in ("waiting", "active"))


async def on_caller_text(call: Any, text: str) -> None:
    """Final caller turn, before translation: dispute words act immediately; cancel requests feed the
    retention loop cap (retention.py)."""
    try:
        retention.on_caller_text(call, text)
    except Exception as e:  # never break a turn over the counter
        log.warning("[%s] retention counter: %s", getattr(call, "call_id", "?"), e)
    await _dispute(call, text)


async def _dispute(call: Any, text: str) -> None:
    cfg = await store.config_snapshot()
    words = [w for w in find_dispute_words([text], cfg["limits"].get("dispute_words", [])) if w not in call.dispute_words]
    if not words:
        return
    call.dispute_words.extend(words)
    log.info("[%s] TRIGGER dispute words: %s", call.call_id, words)
    publish_signals(call)
    if not _in_copilot(call):
        await call.handoff(f"Caller mentioned {', '.join(words)}", trigger="dispute_words",
                           announce=ANNOUNCE.format(why=f"The caller mentioned {', '.join(words)}."))


async def on_caller_mood(call: Any, mood: str, text_en: str) -> None:
    """After translation: mood streak; also catch dispute words that only show up in the English."""
    await _dispute(call, text_en)
    if mood not in ("positive", "neutral", "negative"):
        return
    call.mood = mood
    call.negative_streak = call.negative_streak + 1 if mood == "negative" else 0
    publish_signals(call)
    if call.negative_streak >= 2 and not _in_copilot(call) and not call.dispute_words:
        log.info("[%s] TRIGGER negative sentiment x%d", call.call_id, call.negative_streak)
        await call.handoff("Caller upset twice in a row", trigger="negative_sentiment",
                           announce=ANNOUNCE.format(why="The caller has sounded upset twice in a row."))


async def on_no_sop(call: Any, area: str) -> None:
    """get_sop found nothing live for the request: a teammate handles it (the tool result tells Saathi what to say)."""
    if _in_copilot(call):
        return
    log.info("[%s] TRIGGER no SOP for %r", call.call_id, area)
    await call.handoff(f"No SOP for '{area}'", trigger="no_sop")
