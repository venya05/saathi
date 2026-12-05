"""update_address runs only after Saathi read the pincode back and the caller said yes, in this call."""
from __future__ import annotations

import pytest

from app import store
from app.tools import orders

from .fakedb import FakeDB


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setenv("SAATHI_TODAY", "2026-12-06")
    f = FakeDB()
    monkeypatch.setattr(store, "db", lambda: f)
    store._cache.clear()
    return f


@pytest.fixture
def addr_call(call):
    call.customer_id, call.turns = "c01", []
    return call


KW = dict(order_id="4417", new_address="Indiranagar, Bengaluru", pincode="5 6 0 0 3 8")


async def upd(ctx, **kw):
    return await orders.update_address.__wrapped__(tool_context=ctx, **{**KW, **kw})


async def test_first_call_asks_for_read_back(db, addr_call, ctx):
    p = await upd(ctx)
    assert p.execute is None and p.result["status"] == "confirm_first" and "5 6 0 0 3 8" in p.result["read_back"]


async def test_confirmed_true_without_read_back_is_refused(db, addr_call, ctx):
    addr_call.turns.append({"role": "customer", "text": "haan"})
    p = await upd(ctx, confirmed=True)
    assert p.execute is None and p.result["status"] == "confirm_first"


async def test_needs_a_caller_turn_after_the_read_back(db, addr_call, ctx):
    await upd(ctx)
    p = await upd(ctx, confirmed=True)  # model called twice without hearing the caller
    assert p.execute is None


@pytest.mark.parametrize("yes", ["haan ji, sahi hai", "Yes correct", "aama, sari", "हाँ सही है", "avunu", "ho, barobar"])
async def test_yes_in_any_language_applies(db, addr_call, ctx, yes):
    await upd(ctx)
    addr_call.turns.append({"role": "customer", "text": yes})
    p = await upd(ctx, confirmed=True)
    assert p.execute is not None


@pytest.mark.parametrize("no", ["nahi, 560039 hai", "no that's wrong", "illa"])
async def test_no_or_correction_does_not_apply(db, addr_call, ctx, no):
    await upd(ctx)
    addr_call.turns.append({"role": "customer", "text": no})
    assert (await upd(ctx, confirmed=True)).execute is None


async def test_changed_pincode_needs_a_new_read_back(db, addr_call, ctx):
    await upd(ctx)
    addr_call.turns.append({"role": "customer", "text": "haan"})
    p = await upd(ctx, pincode="560039", confirmed=True)
    assert p.execute is None and "5 6 0 0 3 9" in p.result["read_back"]
