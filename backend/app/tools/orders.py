"""Store + orders connector: get_orders, update_address, create_cod_order."""
from __future__ import annotations

from typing import Any

from google.adk.tools import ToolContext

from .. import store
from . import Plan, call_of, saathi_tool
from ._common import STATUS_WORDS, caller_order, day_words, digits


def _order_view(o: dict[str, Any], products: dict[str, Any]) -> dict[str, Any]:
    v = {
        "order_id": o["id"],
        "items": ", ".join(f'{i["qty"]} x {products.get(i["product_id"], {}).get("name", i["product_id"])}' for i in o["items"]),
        "amount_inr": o["amount_inr"], "status": STATUS_WORDS.get(o["status"], o["status"]),
        "courier": o["courier"], "address": f'{o["address"]} {o["pincode"]}', "payment": o["payment"],
    }
    if o.get("eta"):
        v["expected_delivery"] = o.get("eta_note") or day_words(o["eta"])
    if o.get("delivered_on"):
        v["delivered"] = day_words(o["delivered_on"])
    if o.get("note"):
        v["note"] = o["note"]
    if o.get("refund"):
        v["refund"] = o["refund"]
    if o.get("return_status"):
        v["return_status"] = o["return_status"]
    return v


@saathi_tool("get_orders")
async def get_orders(tool_context: ToolContext, order_id: str = "") -> Plan:
    """Look up the caller's orders and their delivery status.

    Args:
        order_id: A specific order number if the caller said one; leave empty for all their orders.
    """
    call = call_of(tool_context)
    orders, products = await store.orders_for(call.customer_id), await store.get_products()
    if order_id:
        orders = [o for o in orders if o["id"] == digits(order_id)]
        if not orders:
            return Plan(result={"found": False, "message": f"No order {order_id} on this caller's account."},
                        summary=f"Order {order_id} not found", ok=False)
    open_orders = [o for o in orders if o["status"] != "delivered"]
    view = {"open_orders": [_order_view(o, products) for o in open_orders],
            "delivered_orders": [_order_view(o, products) for o in orders if o["status"] == "delivered"][:3],
            "policy": {"id": "POL-SHIP-01", "text": "Metro cities 2-4 days, other cities 4-7 days after dispatch."}}
    if len(open_orders) == 1:
        view["hint"] = f"Only one open order (#{open_orders[0]['id']}): talk about it directly."
    summary = (f"#{open_orders[0]['id']} · {STATUS_WORDS[open_orders[0]['status']]}" if len(open_orders) == 1
               else f"{len(open_orders)} open orders")
    return Plan(result=view, policy_id="POL-SHIP-01", summary=summary)


@saathi_tool("update_address")
async def update_address(tool_context: ToolContext, order_id: str, new_address: str, pincode: str) -> Plan:
    """Change the delivery address of an order that is not packed yet (POL-SHIP-03).
    Needs a verified OTP in this call. Read the pincode back to the caller before calling.

    Args:
        order_id: The order number, e.g. "4417".
        new_address: Area and city, e.g. "Indiranagar, Bengaluru".
        pincode: 6-digit Indian pincode, e.g. "560038".
    """
    call = call_of(tool_context)
    o = await caller_order(call, order_id)
    if not o:
        return Plan(result={"status": "not_found", "message": f"No order {order_id} for this caller."}, ok=False,
                    summary=f"Order {order_id} not found")
    pin = digits(pincode)
    if len(pin) != 6:
        return Plan(result={"status": "invalid_pincode", "message": "Pincode must be 6 digits. Ask again."}, ok=False,
                    summary="Invalid pincode", policy_id="POL-SHIP-03")
    if o["status"] != "placed":
        return Plan(result={"status": "not_allowed_by_policy", "policy_id": "POL-SHIP-03",
                            "message": f"Order is already {STATUS_WORDS[o['status']]}. Address can only change before packing. "
                                       "Offer a delivery reattempt or a return after delivery."},
                    ok=False, policy_id="POL-SHIP-03", summary=f"#{o['id']} already {o['status']}")
    old = f'{o["address"]} {o["pincode"]}'
    new = f"{new_address.strip()} {pin}"

    async def execute() -> dict[str, Any]:
        if not call.dry_run:
            await store.update_doc("orders", o["id"], {
                "address": new_address.strip(), "pincode": pin,
                "address_history": [*(o.get("address_history") or []), {"from": old, "to": new, "call_id": call.call_id}],
            })
        return {"status": "done", "order_id": o["id"], "new_address": new,
                "expected_delivery": o.get("eta_note") or day_words(o.get("eta")),
                "summary": f"#{o['id']} → {new}"}

    return Plan(execute=execute, policy_id="POL-SHIP-03", summary=f"#{o['id']}: {old} → {new}",
                approval={"title": "Change delivery address", "from": old, "to": new,
                          "facts": [f"Order #{o['id']} · Not packed yet", f"{o['courier']} · expected {o.get('eta_note') or day_words(o.get('eta'))}"]})


@saathi_tool("create_cod_order")
async def create_cod_order(tool_context: ToolContext, product_id: str, qty: int = 1, address: str = "", pincode: str = "") -> Plan:
    """Place a new cash-on-delivery order (COD allowed up to the COD limit, POL-COD-01).
    Read back item, total and address before calling.

    Args:
        product_id: Catalogue id, e.g. "p02" (Whey Protein Mango 1 kg).
        qty: Quantity, default 1.
        address: Delivery area and city; empty = the caller's last address.
        pincode: 6-digit pincode; empty = the caller's last pincode.
    """
    call = call_of(tool_context)
    products = await store.get_products()
    p = products.get(product_id)
    if not p or qty < 1:
        return Plan(result={"status": "invalid", "message": "Unknown product or quantity.",
                            "catalogue": {k: f'{v["name"]} Rs {v["price_inr"]}' for k, v in products.items()}},
                    ok=False, summary="Unknown product")
    total = p["price_inr"] * qty
    cfg = await store.config_snapshot()
    cod_max = cfg["limits"].get("cod_max_inr", 5000)
    if total > cod_max:
        return Plan(result={"status": "over_cod_limit", "policy_id": "POL-COD-01",
                            "message": f"Total Rs {total} is above the COD limit of Rs {cod_max}. Offer a UPI payment link instead."},
                    ok=False, policy_id="POL-COD-01", summary=f"Rs {total} over COD limit")
    last = (await store.orders_for(call.customer_id) or [{}])[0]
    addr, pin = address or last.get("address", ""), digits(pincode) or last.get("pincode", "")

    async def execute() -> dict[str, Any]:
        oid = await store.next_order_id() if not call.dry_run else "DRYRUN"
        if not call.dry_run:
            await store.set_doc("orders", oid, {
                "id": oid, "customer_id": call.customer_id, "items": [{"product_id": product_id, "qty": qty}],
                "amount_inr": total, "status": "placed", "address": addr, "pincode": pin, "payment": "COD",
                "courier": "Delhivery", "return_status": None, "eta": None, "created_by_call": call.call_id})
        return {"status": "done", "order_id": oid, "total_inr": total, "address": f"{addr} {pin}",
                "summary": f"COD order #{oid} · Rs {total}"}

    return Plan(execute=execute, policy_id="POL-COD-01", summary=f"COD {qty} x {p['name']} · Rs {total}", value_inr=total,
                approval={"title": "New COD order", "to": f"{qty} x {p['name']} · Rs {total}", "facts": [f"Deliver to {addr} {pin}"]})
