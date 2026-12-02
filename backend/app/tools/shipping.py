"""Shipping + returns connector: create_return, send_replacement."""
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


@saathi_tool("send_replacement")
async def send_replacement(tool_context: ToolContext, order_id: str, reason: str, product_id: str = "", qty: int = 0,
                           photo_received: bool = False) -> Plan:
    """Send a free replacement for a damaged, tampered or wrong item from a delivered order
    (POL-REF-02). Goes to the address on the order. Approval mode by default: say you are checking.

    Args:
        order_id: The original order number, e.g. "3982".
        reason: One of: damaged, tampered, wrong_item.
        product_id: The item to replace, e.g. "p03"; empty means every item in the order.
        qty: How many to replace; 0 means the quantity that was ordered.
        photo_received: True if the customer already sent a photo of the damage.
    """
    call = call_of(tool_context)
    o = await caller_order(call, order_id)
    if not o:
        return Plan(result={"status": "not_found"}, ok=False, summary=f"Order {order_id} not found")
    if o["status"] != "delivered":
        return Plan(result={"status": "not_delivered_yet", "message": "A replacement is only for a delivered order."},
                    ok=False, policy_id="POL-REF-02", summary=f"#{o['id']} not delivered yet")
    if o.get("replacement_order_id"):
        return Plan(result={"status": "already_replaced", "replacement_order_id": o["replacement_order_id"]}, ok=False,
                    summary=f"#{o['id']} already replaced")
    if o.get("refund"):
        return Plan(result={"status": "already_refunded", "message": "This order was refunded; no replacement."}, ok=False,
                    policy_id="POL-REF-02", summary=f"#{o['id']} already refunded")
    reason = reason if reason in ("damaged", "tampered", "wrong_item") else "damaged"
    lines = [i for i in o.get("items", []) if not product_id or i["product_id"] == product_id]
    if not lines:
        return Plan(result={"status": "item_not_in_order", "items": [i["product_id"] for i in o.get("items", [])]},
                    ok=False, summary=f"{product_id} not in #{o['id']}")
    if qty:
        if len(lines) != 1 or not 0 < qty <= lines[0]["qty"]:
            return Plan(result={"status": "invalid_qty"}, ok=False, summary="Invalid quantity")
        lines = [{**lines[0], "qty": qty}]
    products = await store.get_products()
    names = [f"{i['qty']} x {products.get(i['product_id'], {}).get('name', i['product_id'])}" for i in lines]
    value = sum(products.get(i["product_id"], {}).get("price_inr", 0) * i["qty"] for i in lines)
    eta = "in 3 to 4 days"

    async def execute() -> dict[str, Any]:
        new_id = await store.next_order_id()  # read-only in a dry run: quote a realistic number
        if not call.dry_run:
            await store.set_doc("orders", new_id, {
                "id": new_id, "customer_id": call.customer_id, "items": lines, "amount_inr": 0, "status": "placed",
                "address": o["address"], "pincode": o["pincode"], "payment": "replacement", "courier": o.get("courier"),
                "return_status": None, "replacement_for": o["id"], "note": f"replacement: {reason}", "call_id": call.call_id})
            await store.update_doc("orders", o["id"], {"replacement_order_id": new_id})
        return {"status": "done", "replacement_order_id": new_id, "items": names, "delivery": eta,
                "address": f"{o['address']} {o['pincode']}", "summary": f"Replacement #{new_id} for #{o['id']} · {', '.join(names)}"}

    return Plan(execute=execute, policy_id="POL-REF-02", value_inr=value,
                summary=f"Replace {', '.join(names)} from #{o['id']} · {reason}",
                approval={"title": "Send replacement", "from": f"Order #{o['id']} · {reason.replace('_', ' ')}",
                          "to": f"{', '.join(names)} · ₹0 · {o['address']} {o['pincode']}",
                          "facts": [f"Item value ₹{value:,}", "Photo received" if photo_received else "No photo yet",
                                    f"Delivered {day_words(o.get('delivered_on'))}" if o.get("delivered_on") else "Delivered"]})
