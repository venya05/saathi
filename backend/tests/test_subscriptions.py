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
    assert s["cancel_subscription"]["mode"] == "auto"  # seed = live demo state (6 Dec export)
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


async def test_cancel_copilot_hands_off_at_once_with_cancel_prepared(db, sub_call, ctx):
    """No retention gate in code: cancel_subscription goes straight to its Settings mode (Copilot here)."""
    db.data["settings"]["cancel_subscription"]["mode"] = "copilot"
    cancel = subscriptions.cancel_subscription.__wrapped__
    r = await guarded(sub_call, ctx, "cancel_subscription", cancel, reason="too_much_product")
    assert r["status"] == "handed_to_human"
    [h] = sub_call.handoffs
    assert h["prepared"]["tool"] == "cancel_subscription" and h["plan"] is not None
    assert db.data["subscriptions"]["s02"]["status"] == "active"
    done = await h["plan"].execute()  # the teammate runs the prepared action
    assert done["status"] == "done" and db.data["subscriptions"]["s02"]["status"] == "cancelled"


async def test_cancel_off_mode_refuses_and_offers_handoff(db, sub_call, ctx):
    db.data["settings"]["cancel_subscription"]["mode"] = "off"
    r = await guarded(sub_call, ctx, "cancel_subscription", subscriptions.cancel_subscription.__wrapped__, reason="other")
    assert r["status"] == "not_allowed" and db.data["subscriptions"]["s02"]["status"] == "active"


async def test_skip_with_cancel_reason_counts_as_saved(db, sub_call, ctx):
    r = await guarded(sub_call, ctx, "skip_subscription", subscriptions.skip_subscription.__wrapped__, months=1,
                      cancel_reason="forgot_charge")
    assert r["status"] == "done" and sub_call.cancel_intent
    assert sub_call.outcomes[-1]["kind"] == "saved" and sub_call.outcomes[-1]["reason"] == "forgot_charge"


async def test_cancel_in_auto_mode_still_needs_otp(db, sub_call, ctx):
    db.data["settings"]["cancel_subscription"]["mode"] = "auto"
    cancel = subscriptions.cancel_subscription.__wrapped__
    r = await guarded(sub_call, ctx, "cancel_subscription", cancel, reason="other")
    assert r["status"] == "otp_required" and db.data["subscriptions"]["s02"]["status"] == "active"


NO_OFFER_SOP = {"area": "subscriptions", "version": 9, "status": "live", "title": "Cancel at once",
                "steps": ["When a customer wants to cancel, cancel it at once (cancel_subscription). Make no offers."],
                "handoff_rules": [], "allowed_tools": ["cancel_subscription"], "policies": ["POL-SUB-02"]}


async def test_sop_text_drives_retention_code_does_not(db, sub_call, ctx):
    """Behaviour comes from the SOP: whatever the live SOP says is what get_sop serves, and the code adds no offer
    step of its own, so an SOP with no offers cancels on the first cancel_subscription call."""
    from app.tools import policy
    db.data["sops"] = {"subscriptions": NO_OFFER_SOP}
    db.data["settings"]["cancel_subscription"]["mode"] = "auto"
    sub_call.otp_verified, sub_call.no_sop_hits, sub_call.sops_loaded = True, 0, set()
    sub_call.sop_overrides, sub_call.sop_docs = {}, {}
    sop = await guarded(sub_call, ctx, "get_sop", policy.get_sop.__wrapped__, area="subscriptions")
    assert sop["steps"] == NO_OFFER_SOP["steps"] and sub_call.sop_docs["subscriptions"]["version"] == 9
    r = await guarded(sub_call, ctx, "cancel_subscription", subscriptions.cancel_subscription.__wrapped__,
                      reason="too_much_product")
    assert r["status"] == "done" and db.data["subscriptions"]["s02"]["status"] == "cancelled"
    assert sub_call.outcomes[-1]["kind"] == "cancelled" and sub_call.offers_made == 0


def test_seed_subscriptions_sop_v2_is_live_and_v1_in_history():
    from app import demo_reset
    vs = [s for s in demo_reset.load_seed()["sops"] if s["area"] == "subscriptions"]
    live = [s for s in vs if s["status"] == "live"]
    assert [s["version"] for s in live] == [2] and any(s["version"] == 1 and s["status"] == "retired" for s in vs)
    text = " ".join(live[0]["steps"])
    for must in ("ask the reason", "skip", "pause 1–3 months", "pre-debit notice 24 h", "one-time discount",
                 "still want to cancel"):
        assert must in text, must
