"""'Call Saathi yourself' sandbox: dry-run call as a demo customer, SOP version override, scored + saved as persona 'You'."""
from __future__ import annotations

import pytest

from app import store
from testlab import common, runner, sandbox

from .fakedb import FakeDB


class WS:
    async def send_text(self, _): ...
    async def send_bytes(self, _): ...
    async def close(self): ...


@pytest.fixture
def fake(monkeypatch):
    f = FakeDB()
    monkeypatch.setattr(store, "db", lambda: f)
    store._cache.clear()
    f.data["sop_versions"] = {"subscriptions@v3": {"area": "subscriptions", "version": 3, "status": "draft",
                                                   "steps": ["Cancel at once"], "allowed_tools": ["cancel_subscription"]}}
    return f


async def test_prepare_sets_dry_run_testlab_and_sop_override(fake):
    c = await sandbox.prepare(WS(), "c01", "subscriptions", "3")
    assert c.dry_run and c.testlab and c.sandbox
    assert c.sop_overrides["subscriptions"]["version"] == 3
    assert c.sandbox_persona["name"] == "You" and any("subscriptions SOP (v3)" in j for j in c.sandbox_persona["judge"])


async def test_prepare_rejects_unknown_customer_or_version(fake):
    with pytest.raises(sandbox.SandboxError):
        await sandbox.prepare(WS(), "nobody")
    with pytest.raises(sandbox.SandboxError):
        await sandbox.prepare(WS(), "c01", "subscriptions", "9")


async def test_started_then_finish_scores_and_saves(fake, monkeypatch):
    async def judge(p, log_):
        return [{"label": "Language", "ok": True, "note": "ok", "by": "gemini"}], 0, 0

    async def cfg():
        return {"settings": {}, "integrations": {}, "limits": {}}

    async def bot(c, stop):
        await stop.wait()

    monkeypatch.setattr(sandbox.scoring, "judge", judge)
    monkeypatch.setattr(store, "config_snapshot", cfg)
    monkeypatch.setattr(common, "approver_bot", bot)
    monkeypatch.setattr(common, "call_log", lambda c, e, d: {"turns": [], "tool_calls": [], "copilot": None,
                                                              "offers_made": 0, "otp_verified": False, "sops": {},
                                                              "latencies": [700], "cost_usd": 0.01, "duration_s": d})
    c = await sandbox.prepare(WS(), "c01", "subscriptions", "3")
    sandbox.started(c)
    run = runner.RUNS[c.sandbox_run_id]
    assert run["status"] == "running" and run["results"][0]["call_id"] == c.call_id
    out = await sandbox.finish(c, 42.0)
    assert out["status"] == "passed" and out["results"][0]["name"] == "You" and out["mode"] == "sandbox"
    assert fake.data["testlab_runs"][c.sandbox_run_id]["results"][0]["median_latency_ms"] == 700
