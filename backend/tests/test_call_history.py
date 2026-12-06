"""Call history API (GET /api/calls, /api/calls/{id}, /api/calls/{id}/recording) and what a call stores for it."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import call_history, config, main, recording, store
from app.live_session import LiveCall

from .fakedb import FakeDB


@pytest.fixture
def fake(monkeypatch):
    f = FakeDB()
    monkeypatch.setattr(store, "db", lambda: f)
    monkeypatch.setattr(config, "DEMO_ACCESS_CODE", "")
    store._cache.clear()
    f.data["calls"] = {
        f"call_{i}": {"call_id": f"call_{i}", "name": n, "customer_id": cid, "reason": r, "reason_key": k,
                      "started_at": 1000 + i, "outcome": "resolved", "summary_en": s,
                      **({"recording": {"path": "gs://b/x.ogg", "duration_s": 61.0, "format": "ogg/opus"}} if i == 4 else {})}
        for i, (n, cid, r, k, s) in enumerate([
            ("Ramesh Kumar", "c01", "Order #4417", "address_change", "Moved the delivery address to Indiranagar"),
            ("Priya Iyer", "c02", "Pause subscription", "subscription", "Paused the multivitamin for a month"),
            ("Kavya Reddy", "c04", "Order #4413", "where_is_my_order", "Asked for a person"),
            ("Ramesh Kumar", "c01", "Refund ₹600", "refund", "Refund for a wrong item"),
            ("Priya Iyer", "c02", "Cancel subscription", "subscription", "Cancelled after one offer"),
        ])}
    f.data["call_details"] = {"call_4": {"transcript": [{"turn_id": "t1", "role": "agent", "text": "Namaste",
                                                         "text_en": "Hello", "offset_ms": 0}],
                                         "tool_calls": [{"tool": "cancel_subscription", "mode": "auto", "policy_id": "POL-SUB-01",
                                                         "offset_ms": 41000}],
                                         "events": [{"kind": "take_over", "by": "Asha", "offset_ms": 50000}], "followups": []}}
    return f


async def test_list_newest_first_with_cursor(fake):
    p1 = await call_history.list_calls(limit=2)
    assert [c["call_id"] for c in p1["calls"]] == ["call_4", "call_3"] and p1["next_cursor"]
    assert p1["calls"][0]["has_recording"] is True and p1["calls"][1]["has_recording"] is False
    p2 = await call_history.list_calls(limit=2, cursor=p1["next_cursor"])
    assert [c["call_id"] for c in p2["calls"]] == ["call_2", "call_1"]
    p3 = await call_history.list_calls(limit=2, cursor=p2["next_cursor"])
    assert [c["call_id"] for c in p3["calls"]] == ["call_0"] and p3["next_cursor"] is None


async def test_search_by_customer_and_reason(fake):
    ids = lambda r: [c["call_id"] for c in r["calls"]]  # noqa: E731
    assert ids(await call_history.list_calls(q="ramesh")) == ["call_3", "call_0"]
    assert ids(await call_history.list_calls(q="subscription priya")) == ["call_4", "call_1"]
    assert ids(await call_history.list_calls(q="address change")) == ["call_0"]   # reason_key address_change
    assert ids(await call_history.list_calls(q="c04")) == ["call_2"]


def test_routes(fake, monkeypatch):
    c = TestClient(main.app)
    r = c.get("/api/calls?limit=1")
    assert r.status_code == 200 and r.json()["calls"][0]["call_id"] == "call_4"
    assert c.get("/api/calls?cursor=nonsense").status_code == 400
    d = c.get("/api/calls/call_4").json()
    assert d["status"] == "ended" and d["details_available"] and d["transcript"][0]["text_en"] == "Hello"
    assert d["tool_calls"][0]["policy_id"] == "POL-SUB-01" and d["events"][0]["kind"] == "take_over"
    assert d["recording"] == {"available": True, "duration_s": 61.0, "format": "ogg/opus"}
    s = c.get("/api/calls/call_1").json()  # seeded call: no details
    assert s["details_available"] is False and s["transcript"] == [] and s["recording"] == {"available": False}
    assert c.get("/api/calls/call_nope").status_code == 404

    async def url(cid):
        return "https://signed.example/x.ogg" if cid == "call_4" else None
    monkeypatch.setattr(recording, "signed_url", url)
    r = c.get("/api/calls/call_4/recording")
    assert r.status_code == 200 and r.json()["url"].startswith("https://") and r.json()["expires_in_s"] == 600
    assert c.get("/api/calls/call_1/recording").status_code == 404
    assert c.get("/api/calls/..%2Fsecret/recording").status_code == 404


def test_access_code_required(fake, monkeypatch):
    monkeypatch.setattr(config, "DEMO_ACCESS_CODE", "s3cret")
    c = TestClient(main.app)
    for path in ("/api/calls", "/api/calls/call_4", "/api/calls/call_4/recording"):
        assert c.get(path).status_code == 401
    assert c.get("/api/calls/call_4", headers={"X-Demo-Code": "s3cret"}).status_code == 200


def test_details_keep_offsets_tools_and_events():
    c = LiveCall(None, "+919800000210")  # type: ignore[arg-type]
    c.t_start, c.started_ms = 100.0, 5_000
    c.turns = [{"turn_id": "t1", "role": "customer", "text": "Mera OTP 123456 hai", "text_en": "My OTP is 123456",
                "lang": "hinglish", "ts": 6_000, "offset_ms": 1_000, "_internal": 1}]
    c.tool_calls = {"a": {"id": "a", "tool": "refund_order", "mode": "approval", "status": "approved", "policy_id": "POL-REF-02",
                          "summary": "Refund ₹600", "ts": 9_500}, "b": {"id": "b", "tool": "get_orders", "status": "running", "ts": 9_000}}
    c.note_event("take_over", "Asha", "Asha took over the call")
    d = c.details()
    assert d["transcript"] == [{k: v for k, v in c.turns[0].items() if k != "_internal"}]
    assert d["tool_calls"] == [{"id": "a", "tool": "refund_order", "args": None, "mode": "approval", "status": "approved",
                                "policy_id": "POL-REF-02", "summary": "Refund ₹600", "value_inr": None, "action_key": None,
                                "approval_id": None, "ts": 9_500, "turn_id": None, "offset_ms": 4_500}]
    assert d["events"][0]["kind"] == "take_over" and d["events"][0]["by"] == "Asha" and "offset_ms" in d["events"][0]
