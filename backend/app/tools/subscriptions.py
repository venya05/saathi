"""Subscriptions + loyalty connector: skip_subscription, pause_subscription, cancel_subscription, add_to_next_box."""
from __future__ import annotations

from typing import Any

from google.adk.tools import ToolContext

from .. import retention, store
from . import Plan, call_of, saathi_tool
from ._common import add_months, caller_subscription, day_words, today


def _sub_name(s: dict[str, Any], products: dict[str, Any]) -> str:
    return products.get(s["product_id"], {}).get("name", s["product_id"])


@saathi_tool("skip_subscription")
async def skip_subscription(tool_context: ToolContext, subscription_id: str = "", months: int = 1,
                            new_frequency: str = "", discount_inr: int = 0) -> Plan:
    """Skip 1-3 months of a subscription, change its frequency, or (only as the single retention
    offer for 'too expensive') give a one-time discount on the next charge (POL-SUB-01).

    Args:
        subscription_id: e.g. "s01"; empty if the caller has only one subscription.
        months: Months to skip, 1 to 3. Use 0 when only changing frequency or giving a discount.
        new_frequency: Optional: "monthly", "every_2_months" or "every_3_months".
        discount_inr: Optional one-time discount on the next charge, within the retention limit.
    """
    call = call_of(tool_context)
    s = await caller_subscription(call, subscription_id)
    if not s:
        return Plan(result={"status": "not_found"}, ok=False, summary="Subscription not found")
    if not 0 <= months <= 3 or (months == 0 and not new_frequency and not discount_inr):
        return Plan(result={"status": "invalid", "message": "Skip 1-3 months, or change frequency, or a discount."},
                    ok=False, policy_id="POL-SUB-01", summary="Invalid skip")
    if new_frequency and new_frequency not in ("monthly", "every_2_months", "every_3_months"):
        return Plan(result={"status": "invalid_frequency"}, ok=False, summary="Invalid frequency")
    cfg = await store.config_snapshot()
    cap = cfg["limits"].get("retention_discount_max_inr", 200)
    if discount_inr > cap:
        return Plan(result={"status": "over_limit", "message": f"Discount limit is Rs {cap}."}, ok=False,
                    summary=f"Discount above Rs {cap}")
    products = await store.get_products()
    name = _sub_name(s, products)
    new_charge = add_months(s["next_charge"], months) if months else s["next_charge"]
    saved = s["price_inr"] * months if call.cancel_intent and months else 0
    parts = [f"skip {months} month{'s' if months != 1 else ''}"] if months else []
    if new_frequency:
        parts.append(f"frequency → {new_frequency.replace('_', ' ')}")
    if discount_inr:
        parts.append(f"Rs {discount_inr} off next charge")

    async def execute() -> dict[str, Any]:
        patch: dict[str, Any] = {"next_charge": new_charge, "status": "active"}
        if new_frequency:
            patch["frequency"] = new_frequency
        if discount_inr:
            patch["next_charge_discount_inr"] = discount_inr
        if not call.dry_run:
            await store.update_doc("subscriptions", s["id"], patch)
        if call.cancel_intent:
            call.log_outcome("saved", reason=call.cancel_reason, value_inr=s["price_inr"] * max(months, 1) - discount_inr,
                             detail=", ".join(parts))
        return {"status": "done", "subscription": name, "next_charge": day_words(new_charge), "changes": ", ".join(parts),
                "summary": f"{s['id']}: {', '.join(parts)}" + (f" · Rs {saved:,} saved" if saved else "")}

    return Plan(execute=execute, policy_id="POL-SUB-01", summary=f"{name}: {', '.join(parts)}", value_inr=saved or None,
                approval={"title": "Change subscription", "to": ", ".join(parts), "facts": [name]})


@saathi_tool("pause_subscription")
async def pause_subscription(tool_context: ToolContext, months: int, subscription_id: str = "") -> Plan:
    """Pause a subscription for 1-3 months: no charges or deliveries, then it resumes automatically
    (POL-SUB-01). Use when the caller asks to pause (travel, too much stock, a break).

    Args:
        months: Months to pause, 1 to 3.
        subscription_id: e.g. "s02"; empty if the caller has only one subscription.
    """
    call = call_of(tool_context)
    s = await caller_subscription(call, subscription_id)
    if not s:
        return Plan(result={"status": "not_found"}, ok=False, summary="Subscription not found")
    if not 1 <= int(months) <= 3:
        return Plan(result={"status": "invalid", "message": "A pause is 1 to 3 months. Ask how long."}, ok=False,
                    policy_id="POL-SUB-01", summary="Invalid pause length")
    months = int(months)
    if s.get("status") == "cancelled":
        return Plan(result={"status": "not_active", "message": "This subscription is cancelled."}, ok=False,
                    policy_id="POL-SUB-01", summary=f"{s['id']} is cancelled")
    if s.get("status") == "paused":
        return Plan(result={"status": "already_paused", "resumes_on": day_words(s.get("resume_on")) or None,
                            "message": "It is already paused. Offer to change when it resumes only if asked."},
                    ok=False, policy_id="POL-SUB-01", summary=f"{s['id']} already paused")
    name = _sub_name(s, await store.get_products())
    resume_on = add_months(today().isoformat(), months)
    next_charge = max(add_months(s["next_charge"], months), resume_on)
    saved = s["price_inr"] * months if call.cancel_intent else 0  # a pause instead of a cancel keeps revenue

    async def execute() -> dict[str, Any]:
        if not call.dry_run:
            await store.update_doc("subscriptions", s["id"], {"status": "paused", "resume_on": resume_on,
                                                              "next_charge": next_charge})
        if call.cancel_intent:
            call.log_outcome("saved", reason=call.cancel_reason, value_inr=saved, detail=f"pause {months} months")
        return {"status": "done", "subscription": name, "paused_months": months, "resumes_on": day_words(resume_on),
                "next_charge": day_words(next_charge),
                "summary": f"{s['id']}: paused {months} month{'s' if months != 1 else ''}" + (f" · Rs {saved:,} saved" if saved else "")}

    return Plan(execute=execute, policy_id="POL-SUB-01", value_inr=saved or None,
                summary=f"{name}: pause {months} month{'s' if months != 1 else ''}, resumes {day_words(resume_on)}",
                approval={"title": "Pause subscription", "from": name, "to": f"Paused until {day_words(resume_on)}",
                          "facts": [f"Next charge {day_words(next_charge)}"]})


@saathi_tool("cancel_subscription")
async def cancel_subscription(tool_context: ToolContext, reason: str, subscription_id: str = "",
                              caller_insisted: bool = False) -> Plan:
    """Cancel a subscription (POL-SUB-02, no fee). Ask the reason once first. The system enforces
    exactly ONE matched retention offer before cancelling, unless the caller insists ("just cancel")
    or the reason is medical/hardship. After that the system either cancels, or (Copilot mode) hands the
    call to a teammate with the cancellation prepared. If it says otp_required, do the OTP steps.

    Args:
        reason: One of: too_much_product, too_expensive, not_working, forgot_charge, medical_or_hardship, other.
        subscription_id: e.g. "s01"; empty if the caller has only one.
        caller_insisted: True if the caller said "just cancel", repeated the request, or declined the offer.
    """
    call = call_of(tool_context)
    s = await caller_subscription(call, subscription_id)
    if not s:
        return Plan(result={"status": "not_found"}, ok=False, summary="Subscription not found")
    reason = reason if reason in retention.REASONS else "other"
    cfg = await store.config_snapshot()
    cancel_now, offer = retention.cancel_gate(call, reason, caller_insisted, cfg["limits"])
    if not cancel_now:
        return Plan(result={"status": "make_one_offer", "offer": offer,
                            "instruction": "Make this ONE offer now, briefly, in the caller's language. If they accept, "
                                           "do it. If they decline, call cancel_subscription again with caller_insisted=true."},
                    policy_id="POL-SUB-02", summary=f"Reason: {reason} · one offer")
    products = await store.get_products()
    name = _sub_name(s, products)

    async def execute() -> dict[str, Any]:
        if not call.dry_run:
            await store.update_doc("subscriptions", s["id"], {"status": "cancelled", "cancel_reason": reason})
        call.log_outcome("cancelled", reason=reason, value_inr=0)
        return {"status": "done", "subscription": name, "summary": f"{s['id']} cancelled · reason {reason}"}

    return Plan(execute=execute, policy_id="POL-SUB-02", summary=f"Cancel {name} · {reason}",
                approval={"title": "Cancel subscription", "from": name, "to": "Cancelled", "facts": [f"Reason: {reason}"]})


@saathi_tool("add_to_next_box")
async def add_to_next_box(tool_context: ToolContext, product_id: str, subscription_id: str = "", qty: int = 1) -> Plan:
    """Add a one-time item to the caller's next subscription delivery (the single upsell of the call).
    Only after their request is solved and they sound happy.

    Args:
        product_id: Catalogue id, e.g. "p02" (Whey Protein Mango 1 kg, new flavour).
        subscription_id: e.g. "s01"; empty if the caller has only one.
        qty: Quantity, default 1.
    """
    call = call_of(tool_context)
    ok, why = retention.can_upsell(call)
    if not ok:
        return Plan(result={"status": "not_allowed", "message": why}, ok=False, summary=f"Upsell blocked: {why}")
    s = await caller_subscription(call, subscription_id)
    products = await store.get_products()
    p = products.get(product_id)
    if not s or not p:
        return Plan(result={"status": "not_found"}, ok=False, summary="Subscription or product not found")
    value = p["price_inr"] * qty

    async def execute() -> dict[str, Any]:
        if not call.dry_run:
            await store.update_doc("subscriptions", s["id"], {"next_box_addons": [*s.get("next_box_addons", []),
                                                                                   {"product_id": product_id, "qty": qty}]})
        call.upsell_done = True
        call.log_outcome("upsell", value_inr=value, detail=p["name"])
        return {"status": "done", "added": f"{qty} x {p['name']}", "price_inr": value,
                "arrives_with_box": day_words(s["next_charge"]), "summary": f"+ {p['name']} · Rs {value:,}"}

    return Plan(execute=execute, summary=f"Add {p['name']} to next box", value_inr=value,
                approval={"title": "Add to next box", "to": f"{qty} x {p['name']} · Rs {value}", "facts": [s["id"]]})
