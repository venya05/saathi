"""Shipping + returns connector: create_return."""
from __future__ import annotations

from typing import Any

from google.adk.tools import ToolContext

from .. import store
from . import Plan, call_of, saathi_tool
from ._common import caller_order, day_words, within_days


@saathi_tool("create_return")
async def create_return(tool_context: ToolContext, order_id: str, kind: str, reason: str, exchange_product_id: str = "") -> Plan:
    """Start a return or exchange for a delivered, unopened item within 7 days of delivery
    (POL-RET-01, exchanges POL-RET-02). Pickup is free.

    Args:
        order_id: The order number.
        kind: "return" or "exchange".
        reason: Short reason in English, e.g. "wrong flavour".
        exchange_product_id: For exchanges, the product id to send instead, e.g. "p02".
    """
    call = call_of(tool_context)
    o = await caller_order(call, order_id)
    policy = "POL-RET-02" if kind == "exchange" else "POL-RET-01"
    if not o:
        return Plan(result={"status": "not_found"}, ok=False, summary=f"Order {order_id} not found")
    if o["status"] != "delivered":
        return Plan(result={"status": "not_delivered_yet", "message": "Returns start after delivery."}, ok=False,
                    policy_id=policy, summary=f"#{o['id']} not delivered yet")
    if not within_days(o.get("delivered_on"), 7):
        return Plan(result={"status": "outside_window", "policy_id": policy,
                            "message": f"Delivered {day_words(o.get('delivered_on'))}; the 7-day window has passed. Offer a teammate."},
                    ok=False, policy_id=policy, summary=f"#{o['id']} outside 7-day window")
    if o.get("return_status"):
        return Plan(result={"status": "already_requested", "return_status": o["return_status"]}, ok=False, summary="Already requested")
    slot = "tomorrow, 10 am to 1 pm"

    async def execute() -> dict[str, Any]:
        if not call.dry_run:
            await store.update_doc("orders", o["id"], {"return_status": f"{kind} pickup scheduled", "return": {
                "kind": kind, "reason": reason, "exchange_product_id": exchange_product_id or None, "pickup_slot": slot}})
        return {"status": "done", "order_id": o["id"], "kind": kind, "pickup_slot": slot,
                "summary": f"{kind.title()} #{o['id']} · pickup {slot}"}

    return Plan(execute=execute, policy_id=policy, summary=f"{kind.title()} #{o['id']} · {reason}",
                approval={"title": f"Start {kind}", "to": f"Pickup {slot}", "facts": [f"Order #{o['id']}", reason]})
