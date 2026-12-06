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
    assert out["memories"] == {"memory_bank": "off", "local": 1}


def test_reset_needs_code_and_manager(fake, monkeypatch):
    monkeypatch.setattr(config, "DEMO_ACCESS_CODE", "s3cret")
    c = TestClient(main.app)
    assert c.post("/api/demo/reset", headers={"X-Saathi-Role": "manager"}).status_code == 401
    assert c.post("/api/demo/reset", headers={"X-Demo-Code": "s3cret"}).status_code == 403
    r = c.post("/api/demo/reset", headers={"X-Demo-Code": "s3cret", "X-Saathi-Role": "manager"})
    assert r.status_code == 200, r.text
