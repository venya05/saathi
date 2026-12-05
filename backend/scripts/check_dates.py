"""Prove the demo scenarios work on a given day against the REAL Firestore data (read-only, dry-run tools).

    .venv/bin/python -m scripts.check_dates 2026-12-07 2026-12-13 2026-12-20

Each day pins the clock (SAATHI_TODAY) and runs the tool each demo scenario depends on.
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import calls, clock, store  # noqa: E402
from app.tools import load_all, orders, payments, shipping, subscriptions  # noqa: E402
from app.tools._common import day_words  # noqa: E402

load_all()


def fake_call(customer_id: str) -> tuple[SimpleNamespace, SimpleNamespace]:
    c = SimpleNamespace(call_id="check-dates", customer_id=customer_id, dry_run=True, testlab=True, otp_verified=True,
                        cancel_intent=True, cancel_reason="too_much_product", log_outcome=lambda *a, **k: None)
    calls.active[c.call_id] = c
    return c, SimpleNamespace(session=SimpleNamespace(id=c.call_id))


async def day(d: str) -> bool:
    os.environ["SAATHI_TODAY"] = d
    store._cache.clear()
    print(f"\n== {d} (today = {clock.today()})")
    ok = True

    def show(name: str, good: bool, detail: str) -> None:
        nonlocal ok
        ok &= good
        print(f"  {'PASS' if good else 'FAIL'}  {name:38} {detail}")

    pre = await store.preload("+919800000210")
    o = next(o for o in pre["orders"] if o["id"] == "4417")
    call, ctx = fake_call("c01")
    call.turns = []
    kw = dict(tool_context=ctx, order_id="4417", new_address="Indiranagar, Bengaluru", pincode="560038")
    await orders.update_address.__wrapped__(**kw)  # -> confirm_first (read-back gate)
    call.turns.append({"role": "customer", "text": "haan"})
    p = await orders.update_address.__wrapped__(**kw, confirmed=True)
    show("Call 1 Ramesh: #4417 open, eta", o["status"] == "placed" and day_words(o["eta"]) == "tomorrow", f"{o['status']}, eta {o['eta']} ({day_words(o['eta'])})")
    show("Call 1 Ramesh: update_address allowed", p.execute is not None, p.summary)

    _, ctx = fake_call("c02")
    p = await subscriptions.skip_subscription.__wrapped__(tool_context=ctx, months=2)
    s = (await store.subscriptions_for("c02"))[0]
    show("Call 2 Priya: skip 2 months", p.execute is not None and p.value_inr == 1798, f"{p.summary}; next charge {s['next_charge']}")
    p = await payments.refund_order.__wrapped__(tool_context=ctx, order_id="3982", amount_inr=4000, reason="damaged")
    show("Call 2 Priya: refund #3982 -> damaged_item", p.execute is not None and p.action_key == "damaged_item", p.summary)

    _, ctx = fake_call("c12")
    o = await store.get_doc("orders", "4421")
    p = await shipping.create_return.__wrapped__(tool_context=ctx, order_id="4421", kind="return", reason="unopened")
    show("Marathi return #4421 (7-day window)", p.execute is not None, f"delivered {o['delivered_on']} ({day_words(o['delivered_on'])}); {p.summary}")

    for cust, oid in (("c08", "4407"), ("c04", "4403")):
        _, ctx = fake_call(cust)
        p = await shipping.send_replacement.__wrapped__(tool_context=ctx, order_id=oid, reason="damaged")
        show(f"Damaged item #{oid}: replacement", p.execute is not None, p.summary)

    _, ctx = fake_call("c11")
    p = await orders.get_orders.__wrapped__(tool_context=ctx)
    show("Telugu #4420 expected delivery", p.result["open_orders"][0]["expected_delivery"] != "", p.result["open_orders"][0]["expected_delivery"])

    _, ctx = fake_call("c03")
    s = (await store.subscriptions_for("c03"))[0]
    show("Hindi 'forgot the charge' s03", s["next_charge"] > d, f"next charge {s['next_charge']} ({day_words(s['next_charge'])})")
    return ok


async def main() -> None:
    results = [await day(d) for d in (sys.argv[1:] or ["2026-12-07", "2026-12-13", "2026-12-20"])]
    print("\nALL PASS" if all(results) else "\nSOME FAILED")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    asyncio.run(main())
