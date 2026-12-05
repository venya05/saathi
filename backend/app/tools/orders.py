"""Store + orders connector: get_orders, update_address, create_cod_order."""
from __future__ import annotations

import re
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


YES_WORDS = re.compile(r"(?<![a-z])(haan|haa|ha|han|ji haan|yes|yeah|yep|yup|correct|right|sahi|theek|thik|ok|okay|"
                       r"bilkul|aama|aamaa|aam|sari|seri|avunu|ho|hoy|hya|ha ji|confirm|confirmed|perfect|done)(?![a-z])"
                       r"|हाँ|हां|जी|सही|ठीक|ஆமா|சரி|అవును|हो|হ্যাঁ", re.IGNORECASE)
NO_WORDS = re.compile(r"(?<![a-z])(nahi|nahin|no|nope|galat|wrong|illa|illai|venda|kaadu|nako)(?![a-z])"
                      r"|नहीं|गलत|இல்ல|కాదు|না", re.IGNORECASE)


def _caller_turns(call: Any) -> list[dict[str, Any]]:
    return [t for t in getattr(call, "turns", []) if t.get("role") == "customer"]


def said_yes(text: str) -> bool:
    return bool(YES_WORDS.search(text or "")) and not NO_WORDS.search(text or "")


def readback_gate(call: Any, order_id: str, pin: str, address: str, confirmed: bool) -> dict[str, Any] | None:
    """None = go ahead. Otherwise the "confirm_first" result: read back, get a yes, call again with confirmed=true.
    Passes only if this exact order + pincode was read back on this call, a caller turn came after it, and that
    turn is a yes (any of the caller languages)."""
    want = {"order_id": order_id, "pin": pin}
    rb = getattr(call, "address_readback", None)
    if confirmed and rb and {k: rb[k] for k in want} == want:
        after = _caller_turns(call)[rb["caller_turns"]:]
        if after and said_yes(after[-1].get("text", "")):
            return None
    call.address_readback = {**want, "caller_turns": len(_caller_turns(call))}
    spaced = " ".join(pin)
    why = ("" if not confirmed else
           "The caller has not clearly said yes to this exact address and pincode since you read it back. ")
    return {"status": "confirm_first", "read_back": f"{address}, pincode {spaced}",
            "instruction": why + f"Read back the new address and the pincode digit by digit ({spaced}) in the caller's "
                           "language and ask them to confirm. Only after they say yes, call update_address again with "
                           "the same order_id, new_address and pincode, and confirmed=true. If they correct it, use "
                           "the corrected values (that needs a new read-back)."}


@saathi_tool("update_address")
async def update_address(tool_context: ToolContext, order_id: str, new_address: str, pincode: str,
                         confirmed: bool = False) -> Plan:
    """Change the delivery address of an order that is not packed yet (POL-SHIP-03).
    Needs a verified OTP in this call. Two steps: the first call returns "confirm_first" with the address and
    pincode to read back; read them back (pincode digit by digit), ask the caller to confirm, and only after they
    say yes call again with the same values and confirmed=true.

    Args:
        order_id: The order number, e.g. "4417".
        new_address: Area and city, e.g. "Indiranagar, Bengaluru".
        pincode: 6-digit Indian pincode, e.g. "560038".
        confirmed: True only on the second call, after the caller said yes to the read-back.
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
    # Code safety (6 Dec): the change runs only after Saathi read the pincode back and the caller said yes, in this call.
    gate = readback_gate(call, o["id"], pin, new_address.strip(), confirmed)
    if gate:
        return Plan(result=gate, policy_id="POL-SHIP-03", summary=f"Read back {new} · waiting for yes")

    async def execute() -> dict[str, Any]:
        call.address_readback = None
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
async def create_cod_order(tool_context: ToolContext, product_ids: list[str], quantities: list[int] | None = None,
                           address: str = "", pincode: str = "", caller_confirmed: bool = False) -> Plan:
    """Place a new cash-on-delivery order (COD allowed up to the COD limit, POL-COD-01).
    Read back items, total and address before calling. Product ids are in the catalogue in your instructions.

    Args:
        product_ids: Catalogue ids, one per line item, e.g. ["p06", "p08"].
        quantities: Quantity for each product id, same order, e.g. [2, 1]. Empty = 1 each.
        address: Delivery area and city; empty = the caller's last address.
        pincode: 6-digit pincode; empty = the caller's last pincode.
        caller_confirmed: True only after you read back the items, total and delivery address and the caller said yes.
    """
    call = call_of(tool_context)
    products = await store.get_products()
    qtys = list(quantities or []) + [1] * max(0, len(product_ids) - len(quantities or []))
    lines: dict[str, int] = {}
    for pid, q in zip(product_ids, qtys):
        lines[pid] = lines.get(pid, 0) + int(q)
    bad = [pid for pid, q in lines.items() if pid not in products or q < 1]
    if not lines or bad:
        return Plan(result={"status": "invalid", "message": f"Unknown product or quantity: {bad or 'no items'}.",
                            "catalogue": {k: f'{v["name"]} Rs {v["price_inr"]}' for k, v in products.items()}},
                    ok=False, summary="Unknown product")
    total = sum(products[pid]["price_inr"] * q for pid, q in lines.items())
    names = ", ".join(f"{q} x {products[pid]['name']}" for pid, q in lines.items())
    cfg = await store.config_snapshot()
    cod_max = cfg["limits"].get("cod_max_inr", 5000)
    if total > cod_max:
        return Plan(result={"status": "over_cod_limit", "policy_id": "POL-COD-01",
                            "message": f"Total Rs {total} is above the COD limit of Rs {cod_max}. Offer a UPI payment link instead."},
                    ok=False, policy_id="POL-COD-01", summary=f"Rs {total} over COD limit")
    last = (await store.orders_for(call.customer_id) or [{}])[0]
    addr, pin = address or last.get("address", ""), digits(pincode) or last.get("pincode", "")
    if not caller_confirmed:  # rule in code: read back before placing (POL-COD-01 / new_orders SOP)
        return Plan(result={"status": "confirm_first", "items": names, "total_inr": total, "address": f"{addr} {pin}",
                            "instruction": "Read back the items, total and delivery address to the caller and ask them to "
                                           "confirm. Call create_cod_order again with caller_confirmed=true only after they say yes."},
                    policy_id="POL-COD-01", summary=f"Read back first: {names} · Rs {total}")

    async def execute() -> dict[str, Any]:
        oid = await store.next_order_id()  # read-only in a dry run: quote a realistic number
        if not call.dry_run:
            await store.set_doc("orders", oid, {
                "id": oid, "customer_id": call.customer_id, "items": [{"product_id": p, "qty": q} for p, q in lines.items()],
                "amount_inr": total, "status": "placed", "address": addr, "pincode": pin, "payment": "COD",
                "courier": "Delhivery", "return_status": None, "eta": None, "created_by_call": call.call_id})
        return {"status": "done", "order_id": oid, "items": names, "total_inr": total, "address": f"{addr} {pin}",
                "summary": f"COD order #{oid} · {names} · Rs {total}"}

    return Plan(execute=execute, policy_id="POL-COD-01", summary=f"COD {names} · Rs {total}", value_inr=total,
                approval={"title": "New COD order", "to": f"{names} · Rs {total}", "facts": [f"Deliver to {addr} {pin}"]})
