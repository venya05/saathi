"""Approval queue. A tool in Approval mode lands here; the supervisor approves or rejects on the
console; on Approve the backend (not the model) runs the prepared action and tells the live call,
which resumes speaking in well under 2 s."""
from __future__ import annotations

import json
import logging
import time
import uuid
from typing import Any

from . import permissions, store
from .hub import hub

log = logging.getLogger("saathi.approvals")

_pending: dict[str, dict[str, Any]] = {}  # approval_id -> {call, tool, args, plan, tc}


async def create(call: Any, tool: str, args: dict[str, Any], plan: Any, tc: dict[str, Any]) -> dict[str, Any]:
    from .tools import masked_args

    approval_id = "ap_" + uuid.uuid4().hex[:6]
    a = plan.approval or {}
    checks = [{"label": "OTP verified in this call", "ok": bool(call.otp_verified)}]
    if plan.policy_id:
        checks.append({"label": f"{plan.policy_id} allows this", "ok": True})
    approval = {
        "approval_id": approval_id, "call_id": call.call_id, "tool": tool, "args": masked_args(args),
        "title": a.get("title", tool), "from": a.get("from"), "to": a.get("to"), "facts": a.get("facts", []),
        "checks": checks, "created_at": int(time.time() * 1000), "status": "pending",
        "customer": call.pre["customer"]["name"],
    }
    _pending[approval_id] = {"call": call, "tool": tool, "args": args, "plan": plan, "tc": tc, "approval": approval}
    if not getattr(call, "testlab", False):  # Test Call Lab approvals never reach the console
        hub.approvals[approval_id] = approval
        hub.publish({"type": "approval_requested", "approval": approval})
    call.pending_approvals += 1
    call.publish_summary()
    await call.customer_status("checking")
    if not call.dry_run:
        await store.set_doc("approvals", approval_id, approval)
    log.info("[%s] approval %s queued: %s", call.call_id, approval_id, approval["title"])
    return approval


async def resolve(approval_id: str, decision: str, by: str = "supervisor", reason: str = "") -> tuple[bool, str | None]:
    entry = _pending.pop(approval_id, None)
    if entry is None:
        return False, "approval not found or already resolved"
    call, plan, tc, tool, args = entry["call"], entry["plan"], entry["tc"], entry["tool"], entry["args"]
    t0 = time.monotonic()
    approval = hub.approvals.get(approval_id) or entry.get("approval") or {}
    approval.update(status=decision, resolved_by=by, resolved_at=int(time.time() * 1000), reason=reason or None)
    if not getattr(call, "testlab", False):
        hub.publish({"type": "approval_resolved", "approval_id": approval_id, "call_id": call.call_id, "decision": decision, "by": by})
    hub.approvals.pop(approval_id, None)
    call.pending_approvals = max(0, call.pending_approvals - 1)
    permissions.audit(call, tool, args, permissions.Decision(
        "allowed" if decision == "approved" else "blocked", "approval", f"{by} {decision}" + (f": {reason}" if reason else ""),
        key=tc.get("action_key")))

    result = await plan.execute() if decision == "approved" else {}
    if result.get("aborted"):  # execute() re-checked and refused (e.g. the order was refunded meanwhile)
        call.emit_tool({**tc, "status": "error", "summary": result.get("summary", plan.summary)})
        await call.customer_status("ai")
        call.inject_after_turn(f"[System: '{approval.get('title', tool)}' was approved but NOT carried out: "
                               f"{json.dumps(result, ensure_ascii=False)}. Explain this to the caller in their language "
                               f"in one or two sentences.]")
    elif decision == "approved":
        call.actions_done += 1
        call.emit_tool({**tc, "status": "approved", "summary": result.get("summary", plan.summary)})
        await call.customer_status("ai")
        call.inject_after_turn(f"[System: The NutriPunch team APPROVED '{approval.get('title', tool)}' and it is now done. "
                    f"Result: {json.dumps(result, ensure_ascii=False)}. Confirm it to the caller in their language in "
                    f"one or two sentences, then send a short follow-up message with send_followup.]")
    else:
        call.emit_tool({**tc, "status": "rejected", "summary": reason or "Rejected by supervisor"})
        await call.customer_status("ai")
        call.inject_after_turn(f"[System: The NutriPunch team did NOT approve '{approval.get('title', tool)}'"
                    f"{' because: ' + reason if reason else ''}. Apologise briefly in the caller's language, "
                    f"explain simply, and offer an alternative or a teammate.]")
    call.publish_summary()
    if not call.dry_run:
        await store.update_doc("approvals", approval_id, {"status": decision, "resolved_by": by,
                                                          "resolved_at": approval["resolved_at"], "reason": reason or None})
    log.info("[%s] approval %s %s by %s; call resumed in %d ms", call.call_id, approval_id, decision, by,
             (time.monotonic() - t0) * 1000)
    return True, None


def pending() -> list[dict[str, Any]]:
    return [a for a in hub.approvals.values() if a["status"] == "pending"]
