"""Exercise every permission rule through the real tools, without a Live session.

    .venv/bin/python -m scripts.check_tools

Runs in dry-run (no order/subscription writes, no audit rows in BigQuery). It briefly flips one
setting and one connector in Firestore to prove changes apply on the next tool call, then restores them.
"""
from __future__ import annotations

import asyncio
import sys
from types import SimpleNamespace

from app import analytics, approvals, calls, store
from app.hub import hub
from app.live_session import TOOLS, LiveCall
from app import permissions

analytics.publish_audit = lambda entry: None  # keep test audit rows out of BigQuery

FAILS: list[str] = []


def expect(label: str, cond: bool, got: object = "") -> None:
    print(("  ok   " if cond else "  FAIL ") + label + ("" if cond else f"   got: {got}"))
    if not cond:
        FAILS.append(label)


class DummyWS:
    async def send_text(self, _: str) -> None: ...
    async def send_bytes(self, _: bytes) -> None: ...
    async def close(self) -> None: ...


async def make_call(phone: str) -> LiveCall:
    c = LiveCall(DummyWS(), phone, dry_run=True)  # type: ignore[arg-type]
    c.pre = await store.preload(phone)
    c.customer_id = c.pre["customer"]["id"]
    calls.active[c.call_id] = c
    c.injected = []  # type: ignore[attr-defined]
    c.inject = lambda text: c.injected.append(text)  # type: ignore[method-assign]
    return c


async def tool(c: LiveCall, name: str, **args):
    ctx = SimpleNamespace(session=SimpleNamespace(id=c.call_id))
    return await TOOLS[name](tool_context=ctx, **args)


async def address(c: LiveCall, **kw):
    """update_address read-back gate: first call -> confirm_first; caller says yes; second call with confirmed=true."""
    res = await tool(c, "update_address", **kw)
    if res.get("status") != "confirm_first":
        return res
    c.turns.append({"role": "customer", "text": "haan, sahi hai"})
    return await tool(c, "update_address", **kw, confirmed=True)


async def main() -> None:
    otp_codes: dict[str, str] = {}
    q = hub.subscribe()

    def drain() -> None:
        while not q.empty():
            e = q.get_nowait()
            if e.get("type") == "otp_sent":  # consoles get code_masked only; the SMS code is on the call
                assert "code" not in e and e["code_masked"].startswith("••••"), e
                c = calls.active.get(e["call_id"])
                otp_codes[e["call_id"]] = c.otp_codes[-1] if c else ""

    print("Call 1 · Ramesh (Hinglish)")
    r = await make_call("+919800000210")
    res = await tool(r, "get_orders")
    expect("get_orders: exactly one open order #4417", [o["order_id"] for o in res["open_orders"]] == ["4417"], res)
    res = await tool(r, "search_policy", query="address change after packing")
    expect("search_policy finds POL-SHIP-03", res["policies"][0]["id"] == "POL-SHIP-03", res)
    res = await tool(r, "get_sop", area="address")
    expect("get_sop(address) loads steps", "steps" in res, res)
    res = await tool(r, "update_address", order_id="4417", new_address="Indiranagar, Bengaluru", pincode="560038")
    expect("update_address before OTP -> otp_required", res["status"] == "otp_required", res)
    await tool(r, "send_otp"); drain()
    expect("console got only the masked OTP", r.call_id in otp_codes)
    res = await tool(r, "verify_otp", code="000000" if otp_codes[r.call_id] != "000000" else "111111")
    expect("wrong OTP -> wrong_code", res["status"] == "wrong_code", res)
    res = await tool(r, "verify_otp", code=otp_codes[r.call_id])
    expect("right OTP -> verified", res["status"] == "verified" and r.otp_verified, res)
    res = await address(r, order_id="4417", new_address="Indiranagar, Bengaluru", pincode="5 6 0 0 3 8")
    expect("update_address (Approval mode) -> pending_approval", res["status"] == "pending_approval", res)
    ap = approvals.pending()[-1]
    expect("approval card has from/to + checks", ap["from"].startswith("Koramangala") and ap["to"].endswith("560038")
           and all(c["ok"] for c in ap["checks"]), ap)
    ok, err = await approvals.resolve(ap["approval_id"], "approved")
    expect("approve -> executes and tells the call", ok and r.injected and "APPROVED" in r.injected[-1], (err, r.injected))
    res = await tool(r, "update_address", order_id="4410", new_address="X", pincode="560038")
    expect("update_address on a delivered order -> refused by POL-SHIP-03", res["status"] == "not_allowed_by_policy", res)
    res = await tool(r, "change_payment_details", what="card")
    expect("change_payment_details (Off) -> not_allowed", res["status"] == "not_allowed", res)

    print("Settings change applies on the next tool call")
    await store.set_mode("update_address", "auto")
    try:
        res = await address(r, order_id="4417", new_address="HSR Layout, Bengaluru", pincode="560102")
        expect("update_address after switching to Auto -> done at once", res["status"] == "done", res)
    finally:
        await store.set_mode("update_address", "approval")
    await store.set_mode("update_address", "off")
    try:
        res = await tool(r, "update_address", order_id="4417", new_address="HSR Layout, Bengaluru", pincode="560102")
        expect("update_address switched to Off -> not_allowed", res["status"] == "not_allowed", res)
    finally:
        await store.set_mode("update_address", "approval")

    print("Call 2 · Priya (Tamil-English)")
    p = await make_call("+919400000031")
    # Retention follows the SOP (the agent offers); code has no offer gate. A skip instead of a cancel carries the reason.
    res = await tool(p, "skip_subscription", months=2, cancel_reason="too_much_product")
    expect("skip 2 months while cancelling -> Rs 1,798 saved", res["status"] == "done" and "1,798" in res["summary"], res)
    expect("save logged with reason", p.outcomes and p.outcomes[-1]["kind"] == "saved" and p.outcomes[-1]["reason"] == "too_much_product", p.outcomes)
    res = await tool(p, "add_to_next_box", product_id="p02")
    expect("upsell after the request is solved -> done", res["status"] == "done", res)
    res = await tool(p, "add_to_next_box", product_id="p08")
    expect("second upsell in the same call -> refused", res.get("status") == "not_allowed", res)
    res = await tool(p, "refund_order", order_id="3982", amount_inr=4000, reason="damaged")
    expect("refund before OTP -> otp_required", res["status"] == "otp_required", res)
    await tool(p, "send_otp"); drain()
    await tool(p, "verify_otp", code=otp_codes[p.call_id])
    res = await tool(p, "refund_order", order_id="3982", amount_inr=4000, reason="damaged")
    expect("damaged refund Rs 4,000 (> Rs 1,500) -> Copilot", res["status"] == "handed_to_human" and p.state == "copilot", res)
    p2 = await make_call("+919400000031"); p2.otp_verified = True
    res = await tool(p2, "refund_order", order_id="4411", amount_inr=600, reason="wrong_item")
    expect("refund Rs 600 (<= limit) -> Auto", res["status"] == "done", res)
    res = await tool(p2, "refund_order", order_id="3982", amount_inr=2000, reason="other")
    expect("refund Rs 2,000 not damaged -> Approval", res["status"] == "pending_approval", res)
    await approvals.resolve(approvals.pending()[-1]["approval_id"], "rejected", reason="test")
    expect("reject -> call told it was not approved", "did NOT approve" in p2.injected[-1], p2.injected)

    print("send_replacement (tool #15)")
    p3 = await make_call("+919400000031")
    res = await tool(p3, "send_replacement", order_id="3982", reason="damaged", product_id="p03")
    expect("replacement for damaged #3982 -> Approval card", res["status"] == "pending_approval", res)
    ap = approvals.pending()[-1]
    expect("replacement card shows item, ₹0 and photo status", ap["title"] == "Send replacement" and "₹0" in ap["to"]
           and "No photo yet" in ap["facts"], ap)
    ok, _ = await approvals.resolve(ap["approval_id"], "approved")
    expect("approve -> replacement order created (dry run)", ok and "Replacement" in p3.injected[-1], p3.injected[-1:])
    res = await tool(p3, "send_replacement", order_id="4411", reason="damaged", product_id="p99")
    expect("replacement for an item not in the order -> refused", res["status"] in ("item_not_in_order", "not_delivered_yet"), res)
    r2 = await make_call("+919800000210")
    res = await tool(r2, "send_replacement", order_id="4417", reason="damaged")
    expect("replacement for an undelivered order -> refused", res["status"] == "not_delivered_yet", res)

    print("Integrations")
    names = await permissions.available_tools(list(TOOLS))
    expect("Tickets (built in) connected -> create_ticket offered to the agent", "create_ticket" in names, names)
    await store.set_connected("payments", False)
    try:
        names = await permissions.available_tools(list(TOOLS))
        expect("Payments off -> refund_order + send_payment_link removed", "refund_order" not in names and "send_payment_link" not in names, names)
        res = await tool(p2, "refund_order", order_id="4411", amount_inr=100, reason="other")
        expect("Payments off mid-call -> refund blocked", res["status"] == "not_allowed", res)
    finally:
        await store.set_connected("payments", True)
    res = await tool(p2, "get_sop", area="warranty")
    expect("no SOP for 'warranty' -> found: false", res["found"] is False, res)

    print(f"\n{'ALL PASSED' if not FAILS else f'{len(FAILS)} FAILED'}")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    asyncio.run(main())
