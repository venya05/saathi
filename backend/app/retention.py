"""Retention without traps (India's dark-patterns guidelines ban subscription traps).

Cancel intent -> reason asked once -> exactly ONE matched offer. "Just cancel", a repeat, a declined
offer, or a medical/hardship reason -> cancel immediately. Never a second offer.
Upsell: max one per call, only after the caller's request is solved, mood not negative, never on an
escalated call. Enforced in code here; the prompt only explains it.
"""
from __future__ import annotations

from typing import Any

REASONS = ("too_much_product", "too_expensive", "not_working", "forgot_charge", "medical_or_hardship", "other")


def offer_for(reason: str, limits: dict[str, Any]) -> str | None:
    cap = limits.get("retention_discount_max_inr", 200)
    return {
        "too_much_product": "Skip 1-3 months or switch to a slower frequency (skip_subscription), or pause 1-3 months "
                            "(pause_subscription). Suggest skipping 2 months.",
        "too_expensive": f"A one-time discount of up to Rs {cap} on the next box (skip_subscription with discount_inr).",
        "not_working": "A usage tip (take it daily after a workout, with water or milk) or a free flavour swap.",
        "forgot_charge": "Explain the bank sends a pre-debit notice 24 hours before each charge (POL-SUB-03), and offer to skip the next month.",
        "medical_or_hardship": None,
        "other": "Skip the next month instead of cancelling (skip_subscription).",
    }.get(reason, "Skip the next month instead of cancelling (skip_subscription).")


def cancel_gate(call: Any, reason: str, caller_insisted: bool, limits: dict[str, Any]) -> tuple[bool, str | None]:
    """-> (cancel_now, offer_to_make). Records the cancel intent and the reason on the call."""
    call.cancel_intent = True
    call.cancel_reason = reason
    if caller_insisted or reason == "medical_or_hardship" or call.offers_made >= 1:
        return True, None
    offer = offer_for(reason, limits)
    if offer is None:
        return True, None
    call.offers_made += 1
    return False, offer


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
