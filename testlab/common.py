"""Shared pieces of the two Test Call Lab engines: the sandboxed call, the approver bot, the call log."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from app import approvals, calls, store
from app.hub import hub
from app.live_session import LiveCall

log = logging.getLogger("saathi.testlab")

APPROVE_AFTER_S = 1.5  # the "supervisor" bot approves every approval card after this delay


class NullWS:
    """Stands in for the customer's browser socket in the text engine."""

    async def send_text(self, _: str) -> None: ...
    async def send_bytes(self, _: bytes) -> None: ...
    async def close(self) -> None: ...


async def sandbox_call(persona: dict[str, Any], ws: Any, sop_overrides: dict[str, dict[str, Any]] | None) -> LiveCall:
    """A LiveCall in dry-run (no writes to orders/subscriptions, no Firestore audit rows), registered so the
    tools can find it, with the draft SOPs under test in place of the live ones."""
    c = LiveCall(ws, persona["phone"], dry_run=True)
    c.sop_overrides = dict(sop_overrides or {})
    c.testlab = True
    return c


async def preload(c: LiveCall) -> None:
    c.pre = await store.preload(c.phone)
    c.customer_id = c.pre["customer"]["id"]
    c.lang = c.pre["customer"]["preferred_language"]
    calls.active[c.call_id] = c


async def approver_bot(c: LiveCall, stop: asyncio.Event) -> None:
    """Approves every approval card the call raises (tests check that Approval mode was used)."""
    seen: set[str] = set()
    while not stop.is_set():
        for aid, entry in list(approvals._pending.items()):
            if entry["call"] is c and aid not in seen:
                seen.add(aid)
                await asyncio.sleep(APPROVE_AFTER_S)
                await approvals.resolve(aid, "approved", by="testlab")
        await asyncio.sleep(0.2)


def call_log(c: LiveCall, engine: str, duration_s: float, extra_cost: float = 0.0) -> dict[str, Any]:
    cop = c.copilot
    # voice: Saathi's Live tokens + Flash; text: only the Flash tokens counted by the engine (extra_cost)
    cost = c.cost(duration_s) if engine == "voice" else {"total_usd": 0.0}
    return {
        "engine": engine, "duration_s": round(duration_s, 1),
        "turns": [{k: t.get(k) for k in ("role", "text", "text_en", "latency_ms", "interrupted")} for t in c.turns],
        "tool_calls": [dict(tc) for tc in c.tool_calls.values()],
        "copilot": {"trigger": cop["trigger"], "reason": cop["reason"]} if cop else None,
        "offers_made": c.offers_made, "otp_verified": c.otp_verified, "sops": dict(c.sop_docs),
        "latencies": list(c.latencies), "cost_usd": round(cost["total_usd"] + extra_cost, 4),
    }


def cleanup(c: LiveCall) -> None:
    for t in list(c._bg):
        t.cancel()
    calls.active.pop(c.call_id, None)
    for aid, entry in list(approvals._pending.items()):
        if entry["call"] is c:
            approvals._pending.pop(aid, None)
            hub.approvals.pop(aid, None)


def sms_code(c: LiveCall) -> str | None:
    return c.otp_codes[-1] if c.otp_codes else None
