"""pause_subscription (1-3 months, Auto) and cancel_subscription in Copilot mode: ONE offer, then an immediate
handoff with the cancellation prepared (no OTP detour; the teammate verifies)."""
from __future__ import annotations

from typing import Any

import pytest

from app import permissions, store
from app.tools import load_all, run_guarded, subscriptions

from .fakedb import FakeDB

load_all()


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setenv("SAATHI_TODAY", "2026-12-13")
    fake = FakeDB()
    monkeypatch.setattr(store, "db", lambda: fake)
    store._cache.clear()

    async def cfg():
        return {"settings": fake.data["settings"], "integrations": fake.data["integrations"], "limits": fake.limits}

    monkeypatch.setattr(store, "config_snapshot", cfg)
    monkeypatch.setattr(store, "add_doc", lambda *a, **k: _none())
    monkeypatch.setattr(permissions.analytics, "publish_audit", lambda e: None)
    return fake


async def _none():
    return "x"


@pytest.fixture
def sub_call(call):
    call.customer_id = "c01"  # Ramesh, s02 active
    call.otp_verified = False
    call.cancel_intent, call.cancel_reason, call.offers_made = False, None, 0
    call.outcomes: list[dict[str, Any]] = []
    call.log_outcome = lambda kind, reason=None, value_inr=0, detail="": call.outcomes.append(
        {"kind": kind, "reason": reason, "value_inr": value_inr})
    call.handoffs = []

    async def handoff(reason, trigger, prepared=None, plan=None, **kw):
        call.handoffs.append({"reason": reason, "trigger": trigger, "prepared": prepared, "plan": plan})

    call.handoff = handoff
    return call


async def guarded(call, ctx, name, impl, **args):
    return await run_guarded(call, name, impl, {"tool_context": ctx, **args}, args)


def test_seed_modes(db):
    s = db.data["settings"]
    assert s["update_address"]["mode"] == "auto"
    assert s["cancel_subscription"]["mode"] == "copilot"
    assert s["pause_subscription"]["mode"] == "auto" and s["pause_subscription"]["tool"] == "pause_subscription"
    assert "pause_subscription" in db.data["integrations"]["subscriptions"]["tools"]


async def test_pause_is_auto_and_resumes_automatically(db, sub_call, ctx):
    r = await guarded(sub_call, ctx, "pause_subscription", subscriptions.pause_subscription.__wrapped__, months=2)
    assert r["status"] == "done" and r["paused_months"] == 2
    s = db.data["subscriptions"]["s02"]
    assert s["status"] == "paused" and s["resume_on"] == "2027-02-13" and s["next_charge"] >= s["resume_on"]
    assert sub_call.tools[-1]["mode"] == "auto" and sub_call.tools[-1]["status"] == "done"
    assert not sub_call.outcomes  # no cancel intent: not counted as a save


@pytest.mark.parametrize("months", [0, 4])
async def test_pause_rejects_outside_1_to_3_months(db, sub_call, ctx, months):
    r = await guarded(sub_call, ctx, "pause_subscription", subscriptions.pause_subscription.__wrapped__, months=months)
    assert r["status"] == "invalid" and db.data["subscriptions"]["s02"]["status"] == "active"


async def test_pause_already_paused(db, sub_call, ctx):
    sub_call.customer_id = "c06"  # Lakshmi, s04 paused
    r = await guarded(sub_call, ctx, "pause_subscription", subscriptions.pause_subscription.__wrapped__, months=1)
    assert r["status"] == "already_paused"


async def test_pause_instead_of_cancel_counts_as_saved(db, sub_call, ctx):
    sub_call.cancel_intent, sub_call.cancel_reason = True, "too_much_product"
    r = await guarded(sub_call, ctx, "pause_subscription", subscriptions.pause_subscription.__wrapped__, months=3)
    assert r["status"] == "done"
    assert sub_call.outcomes == [{"kind": "saved", "reason": "too_much_product", "value_inr": 699 * 3}]
    assert sub_call.tools[-1]["value_inr"] == 699 * 3


async def test_cancel_copilot_one_offer_then_immediate_handoff_with_cancel_prepared(db, sub_call, ctx):
    cancel = subscriptions.cancel_subscription.__wrapped__
    r1 = await guarded(sub_call, ctx, "cancel_subscription", cancel, reason="too_much_product")
    assert r1["status"] == "make_one_offer" and not sub_call.handoffs
    # caller declines: no OTP was verified, still handed over at once (Copilot), nothing cancelled yet
    r2 = await guarded(sub_call, ctx, "cancel_subscription", cancel, reason="too_much_product", caller_insisted=True)
    assert r2["status"] == "handed_to_human"
    [h] = sub_call.handoffs
    assert h["prepared"]["tool"] == "cancel_subscription" and h["plan"] is not None
    assert db.data["subscriptions"]["s02"]["status"] == "active"
    # the teammate runs the prepared action
    done = await h["plan"].execute()
    assert done["status"] == "done" and db.data["subscriptions"]["s02"]["status"] == "cancelled"


async def test_cancel_never_makes_a_second_offer(db, sub_call, ctx):
    cancel = subscriptions.cancel_subscription.__wrapped__
    await guarded(sub_call, ctx, "cancel_subscription", cancel, reason="too_expensive")
    r = await guarded(sub_call, ctx, "cancel_subscription", cancel, reason="other")  # model forgot caller_insisted
    assert r["status"] == "handed_to_human"


async def test_cancel_in_auto_mode_still_needs_otp(db, sub_call, ctx):
    db.data["settings"]["cancel_subscription"]["mode"] = "auto"
    cancel = subscriptions.cancel_subscription.__wrapped__
    r = await guarded(sub_call, ctx, "cancel_subscription", cancel, reason="other", caller_insisted=True)
    assert r["status"] == "otp_required" and db.data["subscriptions"]["s02"]["status"] == "active"
