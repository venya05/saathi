"""POST /api/testlab/run: mode "text" | "voice"; voice runs count against the daily voice cap."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app import config, guard, main
from testlab import runner


def test_bad_mode_is_400(monkeypatch):
    monkeypatch.setattr(config, "DEMO_ACCESS_CODE", "")
    r = TestClient(main.app).post("/api/testlab/run", json={"persona_ids": ["p1"], "mode": "video"})
    assert r.status_code == 400


def test_voice_mode_over_the_cap_is_429(monkeypatch):
    monkeypatch.setattr(config, "DEMO_ACCESS_CODE", "")

    async def left():
        return 1

    monkeypatch.setattr(guard, "voice_left", left)
    r = TestClient(main.app).post("/api/testlab/run", json={"persona_ids": ["p1", "p3"], "mode": "voice"})
    assert r.status_code == 429 and r.json()["code"] == "daily_limit"


def test_voice_mode_counts_and_returns_mode(monkeypatch):
    monkeypatch.setattr(config, "DEMO_ACCESS_CODE", "")
    counted = []

    async def left():
        return 40

    async def count(n=1, what=""):
        counted.append(n)

    async def no_run(run, overrides):
        return None

    monkeypatch.setattr(guard, "voice_left", left)
    monkeypatch.setattr(guard, "count_voice", count)
    monkeypatch.setattr(runner, "_run", no_run)
    r = TestClient(main.app).post("/api/testlab/run", json={"persona_ids": ["p1", "p3"], "mode": "voice"})
    assert r.status_code == 200 and r.json()["mode"] == "voice" and counted == [2]
