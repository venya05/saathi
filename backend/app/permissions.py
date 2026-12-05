"""The only gate between the agent and side effects. Rules live here, not in the prompt.

Every tool call goes through two steps (see tools.run_guarded):

  check(call, tool, args)      before the tool runs at all
      - connector switched off on the Integrations screen -> blocked
      - every settings row for this tool is Off           -> blocked ("not allowed", offer a handoff)
  decide(call, tool, plan)     after the tool has validated its inputs, before any side effect
      - OTP gate: tools in limits.otp_required_for need verify_otp success in THIS call
        (caller ID alone is not verification) before Saathi does them (Auto / Approval); Copilot rows hand
        over at once and the teammate verifies
      - mode of the specific action row (refunds pick refund_small / refund_large / damaged_item)
        auto -> allowed, approval -> queued, copilot -> handed_off, off -> blocked

Each decision is written to the audit log (Firestore `audit`, Pub/Sub -> BigQuery `saathi.audit`,
and the live console) with the agent identity. This is the fallback for Agent Identity + Gateway.
Settings are re-read through store.config_snapshot(), so edits apply on the next tool call.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from dataclasses import dataclass
from typing import Any

from . import analytics, config, store
from .hub import hub

log = logging.getLogger("saathi.permissions")

OUTCOME = {"auto": "allowed", "approval": "queued", "copilot": "handed_off", "off": "blocked"}
ALWAYS_AVAILABLE = {"get_sop", "search_policy", "verify_otp", "handoff_to_human"}


@dataclass
class Decision:
    outcome: str  # continue | allowed | queued | handed_off | blocked
    mode: str
    reason: str
    key: str | None = None
    code: str | None = None  # machine reason for the agent: connector_off | mode_off | otp_required


def connector_for(tool: str, cfg: dict[str, Any]) -> str | None:
    for name, integ in cfg["integrations"].items():
        if tool in integ.get("tools", []):
            return name
    return None


async def available_tools(all_tools: list[str]) -> list[str]:
    """Tools whose connector is connected (Integrations screen). Used when building the agent."""
    cfg = await store.config_snapshot()
    out = []
    for t in all_tools:
        c = connector_for(t, cfg)
        if t in ALWAYS_AVAILABLE or c is None or cfg["integrations"][c].get("connected"):
            out.append(t)
    return out


async def check(call: Any, tool: str, args: dict[str, Any]) -> Decision:
    cfg = await store.config_snapshot()
    c = connector_for(tool, cfg)
    if c and not cfg["integrations"][c].get("connected"):
        d = Decision("blocked", "off", f"{cfg['integrations'][c]['name']} is not connected", code="connector_off")
        audit(call, tool, args, d)
        return d
    rows = [s for s in cfg["settings"].values() if s.get("tool") == tool]
    if not rows:
        d = Decision("blocked", "off", "no permission row for this action", code="mode_off")
        audit(call, tool, args, d)
        return d
    if all(r["mode"] == "off" for r in rows):
        d = Decision("blocked", "off", f"'{rows[0]['label']}' is set to Off", key=rows[0]["key"], code="mode_off")
        audit(call, tool, args, d)
        return d
    return Decision("continue", "", "")


async def decide(call: Any, tool: str, args: dict[str, Any], action_key: str | None) -> Decision:
    cfg = await store.config_snapshot()
    key = action_key or tool
    row = cfg["settings"].get(key)
    if not row or row.get("tool") != tool:
        d = Decision("blocked", "off", f"no permission row '{key}'", key=key, code="mode_off")
        audit(call, tool, args, d)
        return d
    mode = row["mode"]
    # OTP gate for actions Saathi completes herself (Auto / Approval). Copilot hands the call to a person at once
    # (e.g. a cancellation the caller still wants after the SOP steps): the teammate confirms identity, and the Copilot panel shows
    # whether an OTP was verified (prepared_action.otp_verified).
    if mode in ("auto", "approval") and tool in cfg["limits"].get("otp_required_for", []) and not call.otp_verified:
        d = Decision("blocked", mode, "OTP not verified in this call", key=key, code="otp_required")
        audit(call, tool, args, d)
        return d
    reason = {"auto": "Auto", "approval": "needs a person's approval", "copilot": "a person leads this",
              "off": f"'{row['label']}' is set to Off"}[mode]
    d = Decision(OUTCOME[mode], mode, f"{row['label']}: {reason}", key=key, code="mode_off" if mode == "off" else None)
    audit(call, tool, args, d)
    return d


def args_hash(args: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(args, sort_keys=True, default=str).encode()).hexdigest()[:16]


def audit_note(call: Any, kind: str, target: str, by: str, public: str, private: str = "") -> None:
    """Audit a whisper / say. Consoles and BigQuery get `public` (who -> whom, length); the Firestore audit doc also
    keeps the masked text (`private`) for review."""
    entry = {
        "ts": int(time.time() * 1000), "call_id": call.call_id, "tool": kind, "action_key": target, "mode": "-",
        "decision": "delivered", "reason": public, "agent_identity": f"human:{by}", "args_hash": args_hash({"t": private}),
        "source": "testlab" if call.dry_run else "live",
    }
    log.info("[%s] AUDIT %s -> %s by %s: %s", call.call_id, kind, target, by, public)
    hub.publish({"type": "audit", "entry": entry})
    analytics.publish_audit(entry)
    if not call.dry_run:
        t = asyncio.get_running_loop().create_task(store.add_doc("audit", {**entry, "by": by, "text": private}))
        t.add_done_callback(lambda f: f.exception() and log.warning("audit write failed: %s", f.exception()))


def audit(call: Any, tool: str, args: dict[str, Any], d: Decision) -> None:
    entry = {
        "ts": int(time.time() * 1000), "call_id": call.call_id, "tool": tool, "action_key": d.key,
        "mode": d.mode or "-", "decision": d.outcome, "reason": d.reason,
        "agent_identity": config.AGENT_IDENTITY, "args_hash": args_hash(args),
        "source": "testlab" if call.dry_run else "live",
    }
    log.info("[%s] AUDIT %s %s -> %s (%s)", call.call_id, tool, d.key or "", d.outcome, d.reason)
    if not getattr(call, "testlab", False):
        hub.publish({"type": "audit", "entry": entry})
    analytics.publish_audit(entry)
    if not call.dry_run:
        t = asyncio.get_running_loop().create_task(store.add_doc("audit", entry))
        t.add_done_callback(lambda f: f.exception() and log.warning("audit write failed: %s", f.exception()))
