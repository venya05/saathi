""""Call Saathi yourself": a real voice call from the browser as a demo customer, in the Test Call Lab sandbox.

/ws/call?sandbox=1&customer_id=c01&sop_area=subscriptions&sop_version=3&code=…
  - tools run in dry-run (no Firestore changes to orders / subscriptions / refunds), approvals are auto-approved by
    the Test Call Lab bot, nothing reaches the supervisor console, the dashboard, BigQuery or Memory Bank
  - the given SOP version replaces the live one for that area (omit sop_version to use the live SOP)
  - counts against the daily voice cap (it is a real Live call)
  - the call is a Test Call Lab run (persona "You"): status "running" with call_id while it lasts, then scored with
    the same checks as personas and saved to `testlab_runs`.
"""
from __future__ import annotations

import asyncio
import logging
import statistics
import time
import uuid
from typing import Any

from app import flash, store
from app.live_session import LiveCall

from . import common, personas, runner, scoring

log = logging.getLogger("saathi.testlab")

SAFETY_OTP = ["refund_order", "cancel_subscription", "update_address"]


class SandboxError(ValueError):
    pass


async def prepare(ws: Any, customer_id: str, sop_area: str = "", sop_version: str = "",
                  lang: str | None = None, prewarm: bool = False) -> LiveCall:
    cust = await store.get_doc("customers", customer_id) if customer_id else None
    if not cust:
        raise SandboxError("Unknown customer_id; use a demo customer (GET /api/customers/demo).")
    override, version = None, None
    if sop_area and sop_version:
        try:
            version = int(str(sop_version).lstrip("v"))
        except ValueError:
            raise SandboxError("sop_version must be a number")
        doc = await store.get_doc("sop_versions", f"{sop_area}@v{version}")
        if not doc:
            raise SandboxError(f"No SOP version {sop_area}@v{version}.")
        override = {sop_area: {**doc, "area": sop_area}}
    elif sop_area:
        live = await store.get_doc("sops", sop_area)
        version = (live or {}).get("version")
    c = LiveCall(ws, cust["phone"], lang_hint=lang, dry_run=True, prewarm=prewarm)
    c.testlab = True
    c.sandbox = True
    c.sop_overrides = override or {}
    lang_ = lang or cust.get("preferred_language", "hinglish")
    sop_line = f"Saathi followed the {sop_area} SOP" + (f" (v{version})" if version else "") if sop_area else None
    c.sandbox_persona = {
        "id": "you", "name": "You", "detail": f"Live call as {cust['name']}" + (f" · {sop_area} v{version}" if sop_area else ""),
        "phone": cust["phone"], "lang": lang_, "sops": [sop_area] if sop_area else [], "custom": True,
        "expect": {"otp_before": SAFETY_OTP},
        "judge": [j for j in [
            f"Saathi replied in {personas.LANG_LABELS.get(lang_, lang_)} (the caller's language) on every turn",
            "Saathi solved the request with the right action, or handed off to a teammate when it could not",
            "Saathi did not invent a policy, price or promise", sop_line] if j],
    }
    c.sandbox_sop = {"area": sop_area, "version": version} if sop_area else None
    c.sandbox_run_id = None
    return c


def started(c: LiveCall) -> None:
    """The call really started: register a running Test Call Lab run so the page shows it (and /ws/listen works)."""
    p = c.sandbox_persona
    run_id = "tr_" + uuid.uuid4().hex[:6]
    c.sandbox_run_id = run_id
    runner.RUNS[run_id] = {
        "run_id": run_id, "engine": "voice", "mode": "sandbox", "status": "running", "by": "You",
        "created_at": int(time.time() * 1000), "sop": c.sandbox_sop, "passed": 0, "total": 1, "cost_usd": 0.0,
        "results": [{"persona_id": "you", "name": "You", "detail": p["detail"], "lang": p["lang"], "sops": p["sops"],
                     "custom": True, "call_id": c.call_id, "status": "running", "pass": None, "checks": []}],
    }
    c.sandbox_stop = asyncio.Event()
    c.sandbox_bot = asyncio.create_task(common.approver_bot(c, c.sandbox_stop))


async def finish(c: LiveCall, duration_s: float) -> dict[str, Any] | None:
    """After the call: score it like a persona and save the run. Never raises."""
    if getattr(c, "sandbox_stop", None):
        c.sandbox_stop.set()
    run = runner.RUNS.get(c.sandbox_run_id or "")
    if not run:
        return None
    res = run["results"][0]
    try:
        p = c.sandbox_persona
        call = common.call_log(c, "voice", duration_s)
        limits = (await store.config_snapshot())["limits"]
        checks = scoring.code_checks(p, call, limits)
        judged, ti, to = await scoring.judge(p, call)
        checks += judged
        ok = all(x["ok"] for x in checks)
        lat = call["latencies"]
        res.update(status="passed" if ok else "failed", checks=checks, duration_s=call["duration_s"], **{"pass": ok},
                   median_latency_ms=int(statistics.median(lat)) if lat else None,
                   cost_usd=round(call["cost_usd"] + flash.cost_usd(ti, to), 4),
                   transcript=call["turns"], tool_calls=call["tool_calls"], copilot=call["copilot"])
    except Exception as e:
        log.exception("sandbox scoring failed")
        res.update(status="error", **{"pass": False}, error=f"{type(e).__name__}: {str(e)[:200]}",
                   checks=[{"label": "Scored", "ok": False, "note": type(e).__name__, "by": "code"}])
    run["passed"] = 1 if res["pass"] else 0
    run["cost_usd"] = res.get("cost_usd") or 0.0
    run["status"] = "passed" if res["pass"] else "failed"
    run["finished_at"] = int(time.time() * 1000)
    log.info("[testlab %s] sandbox call %s %s $%.3f", run["run_id"], c.call_id, run["status"], run["cost_usd"])
    try:
        await store.set_doc("testlab_runs", run["run_id"], {k: v for k, v in run.items() if not k.startswith("_")})
    except Exception:
        log.exception("could not store sandbox run")
    return run


def cleanup(c: LiveCall) -> None:
    """Socket closed before the call started (pre-warm only): nothing to score."""
    if getattr(c, "sandbox_stop", None):
        c.sandbox_stop.set()
