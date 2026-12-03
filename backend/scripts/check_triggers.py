"""Copilot triggers: dispute words, negative mood twice, no SOP. No Live session; one tiny real
Gemini Flash call checks the mood label.

    .venv/bin/python -m scripts.check_triggers
"""
from __future__ import annotations

import asyncio
import sys
import time
from types import SimpleNamespace

from app import analytics, calls, flash, store, triggers
from app.hub import hub
from app.live_session import TOOLS, LiveCall

analytics.publish_audit = lambda entry: None
FAILS: list[str] = []


def expect(label: str, cond: bool, got: object = "") -> None:
    print(("  ok   " if cond else "  FAIL ") + label + ("" if cond else f"   got: {got}"))
    if not cond:
        FAILS.append(label)


class FakeWS:
    async def send_text(self, _: str) -> None: ...
    async def send_bytes(self, _: bytes) -> None: ...
    async def close(self) -> None: ...


async def make_call(phone: str) -> LiveCall:
    c = LiveCall(FakeWS(), phone, dry_run=True)  # type: ignore[arg-type]
    c.pre = await store.preload(phone)
    c.customer_id = c.pre["customer"]["id"]
    calls.active[c.call_id] = c
    hub.calls[c.call_id] = c._summary()
    c.injected = []  # type: ignore[attr-defined]
    c.inject = lambda text: c.injected.append(text)  # type: ignore[method-assign]
    return c


async def say_turn(c: LiveCall, text: str = "Theek hai, main teammate ko bula rahi hoon.") -> None:
    """Simulate one complete Saathi turn."""
    c.start_agent_turn(time.monotonic(), audio=True)
    c.agent_turn["text"] = text
    await c.finish_agent_turn(time.monotonic(), interrupted=False)


async def main() -> None:
    cfg = await store.config_snapshot()
    words = cfg["limits"]["dispute_words"]
    print("Dispute word matching")
    cases = [
        ("Main chargeback kar dunga agar refund nahi mila", ["chargeback"]),
        ("Bank mein complaint karunga main", ["bank complaint"]),
        ("मैं कंज्यूमर कोर्ट जाऊँगा", ["consumer court"]),
        ("Naan consumer forum-la complaint pannuven", ["consumer forum"]),
        ("Fir se bataiye, order kab aayega?", []),
        ("I'll go to the consumer court and also do a chargeback", ["chargeback", "consumer court"]),
        ("Mera pincode 560038 hai", []),
    ]
    for text, want in cases:
        got = triggers.find_dispute_words([text], words)
        expect(f"{text!r} -> {want}", sorted(got) == sorted(want), got)

    q = hub.subscribe()
    print("Dispute words -> Copilot after Saathi's announcement")
    c = await make_call("+919400000031")
    await triggers.on_caller_text(c, "Main bank mein complaint karungi aur chargeback bhi")
    expect("handoff, trigger dispute_words, not muted yet", c.copilot and c.copilot["trigger"] == "dispute_words"
           and not c.ai_muted, c.copilot)
    expect("announcement injected (teammate joining, no offers)", c.injected and "bringing in a NutriPunch teammate" in c.injected[-1], c.injected)
    await say_turn(c)
    await asyncio.sleep(0.05)
    expect("after her announcement turn Saathi is muted", c.ai_muted)
    sig = []
    while not q.empty():
        e = q.get_nowait()
        if e.get("type") == "signals" and e.get("call_id") == c.call_id:
            sig.append(e)
    expect("signals event: dispute risk high with the words", sig and sig[-1]["dispute_risk"] == "high"
           and set(sig[-1]["dispute_words"]) == {"bank complaint", "chargeback"}, sig[-1:])
    expect("call summary shows dispute risk high", hub.calls[c.call_id]["dispute_risk"] == "high", hub.calls[c.call_id])

    print("Announcement waits for Saathi's current sentence")
    c2 = await make_call("+919800000210")
    c2.start_agent_turn(time.monotonic(), audio=True)
    await triggers.on_caller_text(c2, "consumer court jaunga")
    expect("not injected while she is speaking", not c2.injected, c2.injected)
    c2.agent_turn["text"] = "Aapka order kal aa jayega."
    await c2.finish_agent_turn(time.monotonic(), interrupted=False)
    await asyncio.sleep(0.05)
    expect("injected when her sentence ends, still not muted", c2.injected and not c2.ai_muted, (c2.injected, c2.ai_muted))
    await say_turn(c2)
    await asyncio.sleep(0.05)
    expect("muted only after the announcement itself", c2.ai_muted)

    print("Mood")
    m = await make_call("+919800000210")
    await triggers.on_caller_mood(m, "negative", "This is the third time I am calling.")
    expect("one negative turn -> streak 1, risk medium, no handoff", m.negative_streak == 1 and m.copilot is None
           and triggers.dispute_risk(m) == "medium", (m.negative_streak, m.copilot))
    await triggers.on_caller_mood(m, "neutral", "Okay.")
    expect("a calm turn resets the streak", m.negative_streak == 0 and triggers.dispute_risk(m) == "low")
    await triggers.on_caller_mood(m, "negative", "Nobody listens.")
    await triggers.on_caller_mood(m, "negative", "Useless service.")
    expect("negative twice in a row -> Copilot (negative_sentiment)", m.copilot and m.copilot["trigger"] == "negative_sentiment", m.copilot)
    _, en, _, _, mood = await flash.translate_turn("Teen baar call kar chuka hoon, koi sun hi nahi raha, bakwas service hai!")
    expect(f"Flash labels an angry Hinglish turn negative ({en!r})", mood == "negative", mood)
    _, _, _, _, mood = await flash.translate_turn("Haan ji, theek hai, thank you.")
    expect("Flash labels a polite turn not negative", mood in ("neutral", "positive"), mood)

    print("No SOP")
    n = await make_call("+919800000210")
    res = await TOOLS["get_sop"](tool_context=SimpleNamespace(session=SimpleNamespace(id=n.call_id)), area="warranty")
    expect("get_sop('warranty') -> not found, Copilot trigger no_sop", res["found"] is False and n.copilot
           and n.copilot["trigger"] == "no_sop", (res, n.copilot))
    expect("tool result tells Saathi to announce the teammate", "bringing in a teammate" in res["instruction"], res)

    print("Escalated calls")
    expect("no upsell after a trigger", not __import__("app.retention", fromlist=["x"]).can_upsell(m)[0])

    print(f"\n{'ALL PASSED' if not FAILS else f'{len(FAILS)} FAILED'}")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    asyncio.run(main())
