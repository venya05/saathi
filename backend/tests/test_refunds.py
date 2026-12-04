"""refund_order: refuses unshipped orders, re-checks inside execute(), one refund per order (idempotency key)."""
from __future__ import annotations

import asyncio
import os
import uuid
from typing import Any

import pytest

from app import permissions, store
from app.tools import load_all, run_guarded
from app.tools import payments

from .conftest import CFG

load_all()
impl = payments.refund_order.__wrapped__


def order(status: str = "delivered", **kw: Any) -> dict[str, Any]:
    return {"id": "3982", "customer_id": "c02", "amount_inr": 4000, "status": status, "payment": "UPI", **kw}


@pytest.fixture
def fake_store(monkeypatch):
    db: dict[str, dict[str, Any]] = {"3982": order()}
    keys: dict[str, dict[str, Any]] = {}

    async def get_doc(coll, doc_id):
        return dict(db[doc_id]) if coll == "orders" and doc_id in db else None

    async def refund_once(order_id, refund):
        await asyncio.sleep(0)  # let concurrent callers interleave, like real I/O
        if db[order_id].get("refund") or store.refund_key(order_id) in keys:
            return False, db[order_id].get("refund")
        db[order_id]["refund"] = refund
        keys[store.refund_key(order_id)] = refund
        return True, None

    async def config_snapshot():
        return CFG

    async def no_audit_store(*a, **k):
        return "x"

    monkeypatch.setattr(store, "get_doc", get_doc)
    monkeypatch.setattr(store, "refund_once", refund_once)
    monkeypatch.setattr(store, "config_snapshot", config_snapshot)
    monkeypatch.setattr(store, "add_doc", no_audit_store)
    monkeypatch.setattr(permissions.analytics, "publish_audit", lambda e: None)
    return db, keys


@pytest.mark.parametrize("status", ["placed", "packed"])
async def test_unshipped_order_is_refused_and_cancellation_offered(fake_store, ctx, status):
    db, _ = fake_store
    db["3982"]["status"] = status
    plan = await impl(tool_context=ctx, order_id="3982", amount_inr=500, reason="other")
    assert plan.execute is None and not plan.ok
    assert plan.result["status"] == "not_shipped"
    assert "cancel" in plan.result["instruction"]


@pytest.mark.parametrize("status", ["shipped", "delivered"])
async def test_shipped_order_can_be_refunded(fake_store, ctx, status):
    db, keys = fake_store
    db["3982"]["status"] = status
    plan = await impl(tool_context=ctx, order_id="3982", amount_inr=500, reason="other")
    result = await plan.execute()
    assert result["status"] == "done" and result["idempotency_key"] == "refund-3982"
    assert db["3982"]["refund"]["amount_inr"] == 500 and "refund-3982" in keys


async def test_execute_aborts_if_refund_appeared_after_planning(fake_store, ctx):
    """Approval / Copilot: the plan was made, then someone refunded the order before Approve."""
    db, _ = fake_store
    plan = await impl(tool_context=ctx, order_id="3982", amount_inr=4000, reason="damaged")
    db["3982"]["refund"] = {"amount_inr": 4000, "call_id": "other-call"}
    result = await plan.execute()
    assert result["status"] == "already_refunded" and result["aborted"]
    assert db["3982"]["refund"]["call_id"] == "other-call"  # untouched


async def test_two_plans_executed_concurrently_refund_once(fake_store, ctx):
    db, keys = fake_store
    p1 = await impl(tool_context=ctx, order_id="3982", amount_inr=1000, reason="other")
    p2 = await impl(tool_context=ctx, order_id="3982", amount_inr=1000, reason="other")
    r1, r2 = await asyncio.gather(p1.execute(), p2.execute())
    assert sorted([r1["status"], r2["status"]]) == ["already_refunded", "done"]
    assert len(keys) == 1


async def test_already_refunded_is_caught_before_planning(fake_store, ctx):
    db, _ = fake_store
    db["3982"]["refund"] = {"amount_inr": 100}
    plan = await impl(tool_context=ctx, order_id="3982", amount_inr=100, reason="other")
    assert plan.execute is None and plan.result["status"] == "already_refunded"


async def test_run_guarded_reports_aborted_refund_as_error(fake_store, ctx, call):
    """Auto path through the permission layer. The order's refund field is gone (pre-check passes) but the
    idempotency key remains: the second refund aborts, shows as an error chip and is not counted as done."""
    db, keys = fake_store
    kwargs = {"tool_context": ctx, "order_id": "3982", "amount_inr": 500, "reason": "other"}
    args = {k: v for k, v in kwargs.items() if k != "tool_context"}
    first = await run_guarded(call, "refund_order", impl, kwargs, args)
    assert first["status"] == "done" and call.actions_done == 1
    db["3982"].pop("refund")
    second = await run_guarded(call, "refund_order", impl, kwargs, args)
    assert second["status"] == "already_refunded" and second["aborted"]
    assert call.tools[-1]["status"] == "error" and call.actions_done == 1
    assert len(keys) == 1


async def test_dry_run_never_writes(fake_store, ctx, call):
    db, keys = fake_store
    call.dry_run = True
    plan = await impl(tool_context=ctx, order_id="3982", amount_inr=500, reason="other")
    assert (await plan.execute())["status"] == "done"
    assert "refund" not in db["3982"] and not keys


@pytest.mark.skipif(os.getenv("SAATHI_FIRESTORE_TESTS") != "1", reason="set SAATHI_FIRESTORE_TESTS=1 to hit Firestore")
async def test_firestore_transaction_refunds_once_under_concurrency():
    """Real Firestore: 5 concurrent refund_once on a scratch order -> exactly one wins. Cleans up after itself."""
    oid = f"test-{uuid.uuid4().hex[:8]}"
    ref = store.db().collection("orders").document(oid)
    key = store.db().collection("refunds").document(store.refund_key(oid))
    await ref.set(order(id=oid))
    try:
        outs = await asyncio.gather(*[store.refund_once(oid, {"amount_inr": 100 + i}) for i in range(5)])
        assert sum(1 for wrote, _ in outs if wrote) == 1
        saved = (await ref.get()).to_dict()["refund"]
        assert (await key.get()).to_dict()["amount_inr"] == saved["amount_inr"]
        wrote, existing = await store.refund_once(oid, {"amount_inr": 999})
        assert not wrote and existing["amount_inr"] == saved["amount_inr"]
    finally:
        await ref.delete()
        await key.delete()
