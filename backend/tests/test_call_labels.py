"""Call labels: the language the caller mostly spoke, and outcome no_action when nothing was handled."""
from __future__ import annotations

from app.live_session import LiveCall


def _call(turns=(), tools=(), lang="english", escalated=False, end_reason="caller_hangup"):
    c = LiveCall(None, "+919800000210")  # type: ignore[arg-type]
    c.lang, c.escalated, c.end_reason = lang, escalated, end_reason
    c.turns = [{"role": r, "text": t, "lang": l} for r, t, l in turns]
    c.tool_calls = {f"tc{i}": {"tool": n, "status": s} for i, (n, s) in enumerate(tools)}
    return c


RAMESH = [  # the 6 Dec rehearsal call that was labelled "English"
    ("customer", "Mujhe mera address change karna tha", "hinglish"),
    ("agent", "Aapka order abhi pack nahi hua hai", "hinglish"),
    ("customer", "Because I have too much of product", "english"),
    ("customer", "Theek hai, pause my subscription for one month", "hinglish"),
    ("customer", "Okay, thank you", "english"),
    ("customer", "Sure.", "english"),
]


def test_main_lang_is_what_the_caller_mostly_spoke():
    c = _call(RAMESH, lang="english")  # latest turn was English
    assert c.main_lang() == "hinglish"
    assert c.lang == "english"  # Saathi still replies in the latest turn's language


def test_main_lang_falls_back_and_ignores_saathi_and_other():
    assert _call([], lang="tamil-english").main_lang() == "tamil-english"
    assert _call([("agent", "Hello there how are you today", "english"), ("customer", "hmm", "other")],
                 lang="hindi").main_lang() == "hindi"


def test_outcome():
    assert _call(tools=[("get_sop", "done"), ("send_otp", "done"), ("verify_otp", "done")]).outcome() == "no_action"
    assert _call(tools=[]).outcome() == "no_action"                          # hung up after the greeting
    assert _call(tools=[("refund_order", "rejected")]).outcome() == "no_action"
    assert _call(tools=[("update_address", "blocked")]).outcome() == "no_action"
    assert _call(tools=[("get_orders", "done")]).outcome() == "resolved"     # order status answered
    assert _call(tools=[("refund_order", "approved")]).outcome() == "resolved"
    assert _call(tools=[("pause_subscription", "done")], escalated=True).outcome() == "handed_off"
    assert _call(end_reason="error").outcome() == "abandoned"
