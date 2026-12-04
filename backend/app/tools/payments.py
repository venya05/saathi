"""Payments connector: refund_order, send_payment_link, change_payment_details (Off by default)."""
from __future__ import annotations

import uuid
from typing import Any

from google.adk.tools import ToolContext

from .. import store
from . import Plan, call_of, saathi_tool
from ._common import caller_order

REFUND_REASONS = ("damaged", "not_delivered", "wrong_item", "other")
SHIPPED = ("shipped", "delivered")  # refunds only once the order has left the warehouse


@saathi_tool("refund_order")
async def refund_order(tool_context: ToolContext, order_id: str, amount_inr: int, reason: str) -> Plan:
    """Refund an order to the original payment method (POL-REF-01; damaged items POL-REF-02).
    Only for orders that have shipped or been delivered; an unshipped order is cancelled instead.
    Needs a verified OTP. Small refunds may be Auto; larger ones need approval; damaged items above
    the limit are handled by a teammate. The system decides.

    Args:
        order_id: The order number, e.g. "3982".
        amount_inr: Refund amount in rupees.
        reason: One of: damaged, not_delivered, wrong_item, other.
    """
    call = call_of(tool_context)
    o = await caller_order(call, order_id)
    if not o:
        return Plan(result={"status": "not_found"}, ok=False, summary=f"Order {order_id} not found")
    if amount_inr <= 0 or amount_inr > o["amount_inr"]:
        return Plan(result={"status": "invalid_amount", "message": f"Refund must be between 1 and Rs {o['amount_inr']}."},
                    ok=False, summary="Invalid refund amount")
    if o["status"] not in SHIPPED:  # nothing has left the warehouse: cancel the order instead of refunding it
        paid = o["payment"] != "COD"
        return Plan(result={
            "status": "not_shipped", "order_status": o["status"], "policy_id": "POL-REF-01",
            "message": f"Order #{o['id']} has not shipped yet ({o['status']}), so it can't be refunded. It can be "
                       "cancelled instead" + (", and a cancelled prepaid order is refunded in full automatically." if paid
                                              else "; it is cash on delivery, so nothing was paid."),
            "instruction": "Explain this in the caller's language and offer to cancel the order. If they want it "
                           "cancelled, call create_ticket with tags [\"order_cancellation\"] and the order number, and tell "
                           "them the team cancels it before dispatch" + (" and the refund follows automatically." if paid else ".")},
            ok=False, policy_id="POL-REF-01", summary=f"#{o['id']} not shipped · offer cancellation")
    if o.get("refund"):
        return Plan(result={"status": "already_refunded", "refund": o["refund"]}, ok=False, summary="Already refunded")
    reason = reason if reason in REFUND_REASONS else "other"
    cfg = await store.config_snapshot()
    limit = cfg["limits"].get("refund_auto_max_inr", 1500)
    key = "refund_small" if amount_inr <= limit else ("damaged_item" if reason == "damaged" else "refund_large")
    policy = "POL-REF-02" if reason == "damaged" else "POL-REF-01"
    method = "UPI" if o["payment"] == "UPI" else "bank transfer"

    async def execute() -> dict[str, Any]:
        refund = {"amount_inr": amount_inr, "reason": reason, "method": method, "status": "initiated",
                  "eta": "2-3 working days" if method == "UPI" else "5-7 working days", "call_id": call.call_id}
        if not call.dry_run:
            # Approval / Copilot can run this seconds or minutes after the checks above: re-check inside a
            # transaction, keyed per order, so a refund is never paid twice.
            wrote, existing = await store.refund_once(o["id"], refund)
            if not wrote:
                return {"status": "already_refunded", "aborted": True, "order_id": o["id"], "refund": existing,
                        "instruction": "This order already has a refund, so nothing new was refunded. Tell the caller "
                                       "the existing refund and its timing; do not promise a second one.",
                        "summary": f"#{o['id']} already refunded · nothing done"}
        return {"status": "done", "idempotency_key": store.refund_key(o["id"]), "order_id": o["id"], **{k: refund[k] for k in ("amount_inr", "method", "eta")},
                "summary": f"Refund Rs {amount_inr:,} on #{o['id']} ({method})"}

    return Plan(execute=execute, action_key=key, policy_id=policy, value_inr=amount_inr,
                summary=f"Refund Rs {amount_inr:,} on #{o['id']} · {reason}",
                approval={"title": f"Refund Rs {amount_inr:,}", "from": f"Order #{o['id']} · Rs {o['amount_inr']:,}",
                          "to": f"Rs {amount_inr:,} to {method}",
                          "facts": [f"Reason: {reason}", f"Above Rs {limit:,} auto limit" if amount_inr > limit else "Within auto limit"]})


@saathi_tool("send_payment_link")
async def send_payment_link(tool_context: ToolContext, amount_inr: int, purpose: str, order_id: str = "") -> Plan:
    """Send a UPI payment link on the caller's messaging channel (POL-PAY-01). Never ask for card
    numbers or UPI PINs.

    Args:
        amount_inr: Amount in rupees.
        purpose: Short description, e.g. "1 x Whey Protein Mango 1 kg".
        order_id: Optional related order number.
    """
    call = call_of(tool_context)
    if amount_inr <= 0:
        return Plan(result={"status": "invalid_amount"}, ok=False, summary="Invalid amount")
    link = f"https://pay.nutripunch.example/u/{uuid.uuid4().hex[:8]}"

    async def execute() -> dict[str, Any]:
        await call.push_followup(f"NutriPunch: pay Rs {amount_inr:,} for {purpose} by UPI: {link} (link valid 24 hours)")
        return {"status": "done", "sent_to": call.pre["customer"]["channel"], "amount_inr": amount_inr,
                "summary": f"UPI link Rs {amount_inr:,} sent"}

    return Plan(execute=execute, policy_id="POL-PAY-01", summary=f"UPI link Rs {amount_inr:,} · {purpose}",
                approval={"title": "Send payment link", "to": f"Rs {amount_inr:,} · {purpose}", "facts": []})


@saathi_tool("change_payment_details")
async def change_payment_details(tool_context: ToolContext, what: str) -> Plan:
    """Change saved payment details (card, bank account, UPI ID) for the caller.

    Args:
        what: What the caller wants to change.
    """
    call_of(tool_context)
    # Off by default in Settings. Even if switched on, Saathi never handles card/UPI credentials on a call.
    return Plan(result={"status": "not_supported",
                        "instruction": "Payment details can only be changed in the NutriPunch app. Never take card or UPI "
                                       "details on a call. Offer a teammate if needed."},
                ok=False, policy_id="POL-PAY-01", summary="Not supported on calls")
