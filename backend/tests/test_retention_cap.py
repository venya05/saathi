"""Code keeps only a loop cap on retention: the 3rd declined offer (4th cancel request) gets a [System] 'cancel now'."""
from __future__ import annotations

from types import SimpleNamespace

from app import retention


def mk():
    msgs: list[str] = []
    c = SimpleNamespace(call_id="t", cancel_intent=False, cancel_reason=None, cancel_requests=0, offers_made=0,
                        cancelled_done=False, inject=msgs.append)
    return c, msgs


def test_cancel_words_detected_in_caller_languages():
    for t in ["I want to cancel my subscription", "subscription band karna hai", "mujhe nahi chahiye, cancel karo",
              "subscription-a niruthunga", "सब्सक्रिप्शन कैंसल कर दो", "please unsubscribe me"]:
        assert retention.is_cancel_request(t), t
    assert not retention.is_cancel_request("where is my order?")


def test_cap_after_three_declined_offers_then_silent():
    c, msgs = mk()
    retention.on_caller_text(c, "cancel my subscription")       # request: no offer declined yet
    assert c.cancel_intent and c.offers_made == 0 and not msgs
    retention.on_caller_text(c, "nahi, cancel hi karo")         # declined offer 1
    retention.on_caller_text(c, "no, just cancel")              # declined offer 2
    assert c.offers_made == 2 and not msgs
    assert retention.on_caller_text(c, "I said cancel it")      # declined offer 3 -> cap
    assert c.offers_made == 3 and len(msgs) == 1 and "NO more retention offers" in msgs[0]
    retention.on_caller_text(c, "cancel")                       # not repeated
    assert len(msgs) == 1


def test_no_counting_after_the_cancellation():
    c, msgs = mk()
    c.cancelled_done = True
    retention.on_caller_text(c, "cancel")
    assert c.cancel_requests == 0
