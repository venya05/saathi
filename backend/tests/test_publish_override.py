"""Publishing an SOP draft: 409 tests_required with the latest results; override + note publishes anyway and records it."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import config, main, sops, store

from .fakedb import FakeDB

AREA = "returns"


@pytest.fixture
def fake(monkeypatch):
    f = FakeDB()
    monkeypatch.setattr(store, "db", lambda: f)
    monkeypatch.setattr(config, "DEMO_ACCESS_CODE", "")
    store._cache.clear()
    audits: list[dict] = []

    async def cfg():
        return {"settings": f.data["settings"], "integrations": f.data["integrations"],
                "limits": {**f.limits, "sop_publish_requires_manager": f.limits.get("_mgr", False)}}

    async def add_doc(coll, data):
        audits.append(data)
        return "x"

    monkeypatch.setattr(store, "config_snapshot", cfg)
    monkeypatch.setattr(store, "add_doc", add_doc)
    base = {"area": AREA, "title": "Returns", "steps": ["Book a pickup with create_return"], "allowed_tools": ["create_return"],
            "policies": [], "when_to_use": "", "handoff_rules": []}
    f.data["sop_versions"] = {f"{AREA}@v1": {**base, "id": f"{AREA}@v1", "version": 1, "status": "live"},
                              f"{AREA}@v2": {**base, "id": f"{AREA}@v2", "version": 2, "status": "draft",
                                             "steps": ["Book a pickup with create_return", "Say the slot"],
                                             "updated_at": 100}}
    f.data["sops"] = {AREA: f.data["sop_versions"][f"{AREA}@v1"]}
    f.audits = audits
    return f


def client():
    return TestClient(main.app)


H = {"X-Saathi-Role": "agent", "X-Saathi-Name": "Asha"}


def test_untested_draft_gets_409_with_results(fake):
    r = client().post(f"/api/sops/{AREA}/versions/2/publish", headers=H, json={})
    assert r.status_code == 409 and r.json()["code"] == "tests_required"
    assert r.json()["tests"]["tested"] is False and r.json()["can_override"] is True


def test_override_needs_a_note(fake):
    r = client().post(f"/api/sops/{AREA}/versions/2/publish", headers=H, json={"override": True})
    assert r.status_code == 400 and r.json()["code"] == "note_required"


def test_override_publishes_with_failing_tests_and_records_it(fake):
    fake.data["sop_versions"][f"{AREA}@v2"]["last_test"] = {"run_id": "tr_1", "passed": False, "passed_count": 2,
                                                            "total": 3, "at": 200}
    r = client().post(f"/api/sops/{AREA}/versions/2/publish", headers=H, json={})
    assert r.status_code == 409 and r.json()["tests"]["tests_passed"] == 2
    r = client().post(f"/api/sops/{AREA}/versions/2/publish", headers=H,
                      json={"override": True, "note": "Persona p9 flaky, fix tomorrow"})
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["status"] == "live" and v["tests_passed"] == 2 and v["tests_total"] == 3
    assert v["override_note"] == "Persona p9 flaky, fix tomorrow" and v["published_with_override"] is True
    assert fake.data["sops"][AREA]["version"] == 2
    a = fake.audits[-1]
    assert a["action"] == "published" and a["override"] is True
    assert a["summary"] == "Published with 2 of 3 tests passing by Asha"


def test_untested_override_says_not_tested(fake):
    r = client().post(f"/api/sops/{AREA}/versions/2/publish", headers=H, json={"override": True, "note": "urgent"})
    assert r.status_code == 200 and r.json()["tests_label"] == "not tested" and r.json()["tests_total"] is None
    assert fake.audits[-1]["summary"] == "Published without tests by Asha"


def test_manager_rule_still_applies_with_override(fake):
    fake.limits["_mgr"] = True
    r = client().post(f"/api/sops/{AREA}/versions/2/publish", headers=H, json={"override": True, "note": "x"})
    assert r.status_code == 403 and r.json()["code"] == "needs_manager"


def test_passing_tests_publish_without_override(fake):
    fake.data["sop_versions"][f"{AREA}@v2"]["last_test"] = {"run_id": "tr_2", "passed": True, "passed_count": 3,
                                                            "total": 3, "at": 200}
    r = client().post(f"/api/sops/{AREA}/versions/2/publish", headers=H, json={})
    assert r.status_code == 200 and r.json()["published_with_override"] is False
