"""POST /api/demo/reset: seed state back for the demo customers; code + manager role required."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import config, demo_reset, main, store

from .fakedb import FakeDB


@pytest.fixture
def fake(monkeypatch):
    f = FakeDB()
    monkeypatch.setattr(store, "db", lambda: f)
    monkeypatch.setattr(config, "AGENT_ENGINE_ID", "")
    store._cache.clear()
    return f


async def test_reset_restores_seed(fake):
    seed = demo_reset.load_seed()
    o = next(iter(fake.data["orders"].values()))
    o["status"] = "refunded"
    fake.data["orders"]["NP-9999"] = {"id": "NP-9999", "customer_id": o["customer_id"], "status": "placed"}
    fake.data["otps"] = {"c1": {"hash": "x"}}
    fake.data["refunds"] = {"refund-1": {}}
    fake.data["approvals"] = {"ap_1": {}}
    fake.data["tickets"] = {"t1": {}}
    fake.data["memories"] = {seed["customers"][0]["id"]: {"notes": ["x"]}}
    area = seed["sops"][0]["area"]
    fake.data["sop_versions"] = {f"{area}@v9": {"status": "live"}}
    fake.data["sops"] = {area: {"version": 9}}

    out = await demo_reset.reset("test")

    assert "NP-9999" not in fake.data["orders"]
    assert fake.data["orders"][str(o["id"])]["status"] == next(x for x in seed["orders"] if x["id"] == o["id"])["status"]
    for c in ("otps", "refunds", "approvals", "tickets"):
        assert fake.data[c] == {}
    assert fake.data["memories"] == {}
    assert f"{area}@v9" not in fake.data["sop_versions"]
    want = next(x["version"] for x in seed["sops"] if x["area"] == area and x["status"] == "live")
    assert fake.data["sops"][area]["version"] == want
    assert out["memories"] == {"memory_bank": "off", "local": 1, "before": {"memory_bank": "off", "local": 1},
                               "after": {"memory_bank": "off", "local": 0}}


async def test_reset_clears_console_hub(fake):
    from app.hub import hub
    q = hub.subscribe()
    try:
        hub.calls = {"call_live": {"call_id": "call_live", "started_at": 1}}
        hub.ended = {"call_old": {"call_id": "call_old", "ended": True}}
        hub.history = {"call_old": [{"type": "transcript"}], "call_live": [{"type": "transcript", "call_id": "call_live"}]}
        hub.approvals = {"ap1": {"approval_id": "ap1", "call_id": "call_old", "status": "pending"},
                         "ap2": {"approval_id": "ap2", "call_id": "call_live", "status": "pending"}}
        out = await demo_reset.reset("test")
        assert out["hub"] == {"ended": 1, "history": 1, "approvals": 1}
        assert hub.ended == {} and list(hub.history) == ["call_live"] and list(hub.approvals) == ["ap2"]
        snap = q.get_nowait()  # open consoles are cleaned at once
        assert snap["type"] == "snapshot" and snap["recent"] == [] and [a["approval_id"] for a in snap["approvals"]] == ["ap2"]
        assert q.get_nowait()["call_id"] == "call_live"  # live call replay follows
    finally:
        hub.unsubscribe(q)
        hub.calls, hub.ended, hub.history, hub.approvals = {}, {}, {}, {}


async def test_reset_counts_bank_memories(fake, monkeypatch):
    monkeypatch.setattr(config, "AGENT_ENGINE_ID", "123")
    bank = {"c01": 2, "c02": 1}
    monkeypatch.setattr(demo_reset, "_bank_list", lambda cids: [object()] * sum(n for c, n in bank.items() if c in cids))

    async def delete(cids):
        n = sum(bank.values())
        bank.clear()
        return n
    monkeypatch.setattr(demo_reset, "_delete_bank_memories", delete)
    out = await demo_reset.reset("test")
    assert out["memories"]["before"]["memory_bank"] == 3
    assert out["memories"]["memory_bank"] == 3
    assert out["memories"]["after"]["memory_bank"] == 0


def test_reset_needs_code_and_manager(fake, monkeypatch):
    monkeypatch.setattr(config, "DEMO_ACCESS_CODE", "s3cret")
    c = TestClient(main.app)
    assert c.post("/api/demo/reset", headers={"X-Saathi-Role": "manager"}).status_code == 401
    assert c.post("/api/demo/reset", headers={"X-Demo-Code": "s3cret"}).status_code == 403
    r = c.post("/api/demo/reset", headers={"X-Demo-Code": "s3cret", "X-Saathi-Role": "manager"})
    assert r.status_code == 200, r.text
