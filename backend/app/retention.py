"""Retention safety rails (code), not retention behaviour.

What Saathi asks, explains and offers when a caller wants to cancel comes from the brand's subscriptions SOP
(get_sop("subscriptions")); whether cancel_subscription runs, needs approval or goes to a teammate comes from
Settings (+ the OTP rule in permissions.py). Code only enforces:
  - a loop cap: at most RETENTION_OFFER_CAP retention offers per call. Each time the caller repeats the cancel
    request after Saathi has replied, one offer counts as declined. At the cap Saathi gets a [System] message:
    no more offers, cancel now (cancel_subscription; Settings decide auto / approval / teammate).
  - never refuse a cancellation the caller insists on: cancel_subscription itself has no retention gate.
  - upsell: max one per call, only after the request is solved, mood not negative, never on an escalated call.
"""
from __future__ import annotations

import logging
import re
from typing import Any

log = logging.getLogger("saathi.retention")

RETENTION_OFFER_CAP = 3
REASONS = ("too_much_product", "too_expensive", "not_working", "forgot_charge", "medical_or_hardship", "other")

# Spoken cancel requests (English, Hinglish, Hindi script, Tamil-English).
CANCEL_PATTERNS = [
    r"\bcancel", r"\bunsubscribe", r"\bstop (?:my |the |this )?subscription", r"\bend (?:my |the )?subscription",
    r"\bband kar", r"\bband karo", r"\bband karna", r"\bbandh kar", r"\bnahi chahiye subscription",
    r"\bsubscription nahi chahiye", r"\bniruth", r"\bnirutha", r"\bvendam", r"\bvenaam",
    "कैंसल", "बंद कर", "रद्द",
]
_CANCEL_RE = re.compile("|".join(CANCEL_PATTERNS), re.IGNORECASE)

CAP_MSG = ("[System: The caller has asked to cancel {n} times. Safety rule: make NO more retention offers. Call "
           "cancel_subscription now with their reason (the system decides whether it runs, needs approval or goes to "
           "a teammate) and confirm it calmly in their language.]")


def is_cancel_request(text: str) -> bool:
    return bool(text and _CANCEL_RE.search(text))


def note_cancel_intent(call: Any, reason: str | None = None) -> None:
    call.cancel_intent = True
    if reason and reason in REASONS:
        call.cancel_reason = reason
    elif reason and not getattr(call, "cancel_reason", None):
        call.cancel_reason = "other"


def cap_reached(call: Any) -> bool:
    return getattr(call, "offers_made", 0) >= RETENTION_OFFER_CAP


def on_caller_text(call: Any, text: str) -> bool:
    """Final caller turn. -> True if the cap message was sent on this turn."""
    if not is_cancel_request(text) or getattr(call, "cancelled_done", False):
        return False
    first = not call.cancel_intent
    note_cancel_intent(call)
    call.cancel_requests = getattr(call, "cancel_requests", 0) + 1
    if first or call.cancel_requests < 2:
        return False
    call.offers_made += 1  # the caller repeated the request: the offer in between was declined
    log.info("[%s] retention: cancel request #%d (declined offers %d/%d)", call.call_id, call.cancel_requests,
             call.offers_made, RETENTION_OFFER_CAP)
    if call.offers_made == RETENTION_OFFER_CAP:
        call.inject(CAP_MSG.format(n=call.cancel_requests))
        return True
    return False


def can_upsell(call: Any) -> tuple[bool, str]:
    if call.upsell_done:
        return False, "Only one upsell per call, and it has already been made."
    if call.escalated:
        return False, "No upsell on an escalated call."
    if call.mood == "negative":
        return False, "The caller is upset; no upsell."
    if call.actions_done < 1:
        return False, "Solve the caller's request first; upsell only afterwards."
    return True, ""
