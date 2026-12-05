"""Seeded order / delivery / subscription dates are offsets from today, resolved at read time: every demo
scenario must work on any day through the finale (18-19 Dec) and teardown eve (20 Dec) without re-seeding."""
from __future__ import annotations

from datetime import date

import pytest

from app import clock, store
from app.tools import load_all, orders, payments, shipping, subscriptions
from app.tools._common import day_words

from .conftest import FakeCall
from .fakedb import FakeDB

load_all()
DAYS = ["2026-12-05", "2026-12-07", "2026-12-13", "2026-12-18", "2026-12-19", "2026-12-20"]


@pytest.fixture(params=DAYS)
def day(request, monkeypatch):
    monkeypatch.setenv("SAATHI_TODAY", request.param)
    fake = FakeDB()
    monkeypatch.setattr(store, "db", lambda: fake)
    store._cache.clear()
    store.invalidate_config()

    async def cfg():
        return {"settings": fake.data["settings"], "integrations": fake.data["integrations"], "limits": fake.limits}

    monkeypatch.setattr(store, "config_snapshot", cfg)
    return date.fromisoformat(request.param)


def test_clock_is_pinnable_and_ist(day):
    assert clock.today() == day


async def test_seed_dates_resolve_relative_to_today(day):
    for o in [o for c in ("c01", "c02", "c03", "c05", "c09", "c11", "c12") for o in await store.orders_for(c)]:
        if o["status"] == "delivered":
            assert date.fromisoformat(o["delivered_on"]) < day
        else:
            assert date.fromisoformat(o["eta"]) > day, o["id"]
    for c in ("c01", "c02", "c03", "c06"):
        for s in await store.subscriptions_for(c):
            assert date.fromisoformat(s["next_charge"]) > day


async def test_call1_ramesh_order_4417_is_open_and_address_can_change(day, call, ctx):
    pre = await store.preload("+919800000210")
    open_orders = [o for o in pre["orders"] if o["status"] != "delivered"]
    assert [o["id"] for o in open_orders] == ["4417"]
    assert day_words(open_orders[0]["eta"]) == "tomorrow"
    call.customer_id = "c01"
    call.turns = []
    kw = dict(tool_context=ctx, order_id="4417", new_address="Indiranagar, Bengaluru", pincode="560038")
    plan = await orders.update_address.__wrapped__(**kw)
    assert plan.execute is None and plan.result["status"] == "confirm_first"   # read back first
    call.turns.append({"role": "customer", "text": "haan, sahi hai"})
    plan = await orders.update_address.__wrapped__(**kw, confirmed=True)
    assert plan.execute is not None


async def test_call2_priya_skip_upsell_and_damaged_refund(day, call, ctx):
    call.customer_id = "c02"
    call.cancel_intent, call.cancel_reason = True, "too_much_product"
    call.log_outcome = lambda *a, **k: None
    plan = await subscriptions.skip_subscription.__wrapped__(tool_context=ctx, months=2)
    assert plan.execute is not None and plan.value_inr == 1798
    s = (await store.subscriptions_for("c02"))[0]
    assert date.fromisoformat(s["next_charge"]) > day
    plan = await payments.refund_order.__wrapped__(tool_context=ctx, order_id="3982", amount_inr=4000, reason="damaged")
    assert plan.execute is not None and plan.action_key == "damaged_item"


async def test_marathi_return_4421_is_inside_the_7_day_window(day, call, ctx):
    call.customer_id = "c12"
    plan = await shipping.create_return.__wrapped__(tool_context=ctx, order_id="4421", kind="return", reason="unopened")
    assert plan.execute is not None, plan.result


@pytest.mark.parametrize("cust,order_id", [("c08", "4407"), ("c04", "4403"), ("c02", "3982")])
async def test_damaged_item_personas_have_delivered_orders(day, call, ctx, cust, order_id):
    call.customer_id = cust
    plan = await shipping.send_replacement.__wrapped__(tool_context=ctx, order_id=order_id, reason="damaged")
    assert plan.execute is not None, plan.result


async def test_telugu_order_4420_arrives_in_the_future(day, call, ctx):
    call.customer_id = "c11"
    plan = await orders.get_orders.__wrapped__(tool_context=ctx)
    [o] = plan.result["open_orders"]
    assert o["order_id"] == "4420" and o["expected_delivery"] in ("day after tomorrow",) + tuple(
        f"{n} {m}" for n in range(1, 32) for m in ("December", "January"))


def test_real_change_wins_over_offset():
    doc = {"id": "s01", "next_charge_offset_days": 8, "next_charge": "2027-02-10"}
    assert clock.resolve("subscriptions", doc)["next_charge"] == "2027-02-10"
