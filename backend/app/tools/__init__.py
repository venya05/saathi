"""Saathi tools. One file per connector group; every tool is registered with @saathi_tool, which is
the ONLY way into the agent, and which forces this sequence on every call:

    permissions.check()   connector on? action not Off?           -> else "not_allowed"
    tool body             validate against data + policy, return a Plan (no side effects yet)
    permissions.decide()  OTP gate + Auto / Approval / Copilot / Off for the specific action
    act                   Auto: run plan.execute()   Approval: queue it (approvals.py)
                          Copilot: hand the call to a person   Off: refuse, offer a handoff

The prompt can never bypass this: side effects live only inside plan.execute().
"""
from __future__ import annotations

import functools
import inspect
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from google.adk.tools import ToolContext

from .. import calls, permissions
from ..privacy import mask_text

log = logging.getLogger("saathi.tools")


@dataclass
class Plan:
    """What a tool wants to do. Read-only tools / validation failures set `result` and no `execute`."""
    result: dict[str, Any] | None = None
    execute: Callable[[], Awaitable[dict[str, Any]]] | None = None
    action_key: str | None = None   # settings row deciding the mode (default: the tool name)
    policy_id: str | None = None
    summary: str = ""
    value_inr: int | None = None
    approval: dict[str, Any] | None = None  # {title, from, to, facts[]} for the approval card
    ok: bool = True
    extra: dict[str, Any] = field(default_factory=dict)


REGISTRY: dict[str, Callable[..., Awaitable[dict[str, Any]]]] = {}


def call_of(tool_context: ToolContext) -> Any:
    call = calls.get(tool_context.session.id)
    if call is None:
        raise RuntimeError(f"no live call for session {tool_context.session.id}")
    return call


def saathi_tool(name: str):
    def deco(impl: Callable[..., Awaitable[Plan]]):
        @functools.wraps(impl)  # ADK reads the signature + docstring of impl through __wrapped__
        async def wrapper(**kwargs: Any) -> dict[str, Any]:
            call = call_of(kwargs["tool_context"])
            args = {k: v for k, v in kwargs.items() if k != "tool_context"}
            return await run_guarded(call, name, impl, kwargs, args)

        # The model sees a dict result, not the internal Plan: fix the advertised return type.
        wrapper.__annotations__ = {**impl.__annotations__, "return": "dict[str, Any]"}
        wrapper.__signature__ = inspect.signature(impl).replace(return_annotation=dict[str, Any])  # type: ignore[attr-defined]
        wrapper.__saathi_guarded__ = True  # type: ignore[attr-defined]
        REGISTRY[name] = wrapper
        return wrapper

    return deco


def masked_args(args: dict[str, Any]) -> dict[str, Any]:
    return {k: ("••••••" if k == "code" else mask_text(v) if isinstance(v, str) else v) for k, v in args.items()}


async def run_guarded(call: Any, tool: str, impl: Callable[..., Awaitable[Plan]], kwargs: dict[str, Any],
                      args: dict[str, Any]) -> dict[str, Any]:
    from .. import approvals  # local import: approvals imports this module

    tc = {"id": "tc_" + uuid.uuid4().hex[:6], "tool": tool, "args": masked_args(args), "mode": "auto",
          "status": "running", "ts": int(time.time() * 1000)}
    if getattr(call, "ai_muted", False):  # a teammate has the call (Copilot): Saathi must not act
        return {"status": "paused", "instruction": "A teammate is handling the call. Stay silent and do nothing."}
    call.emit_tool(tc)

    pre = await permissions.check(call, tool, args)
    if pre.outcome == "blocked":
        return blocked(call, tc, pre)

    try:
        plan = await impl(**kwargs)
    except Exception as e:
        log.exception("[%s] tool %s failed", call.call_id, tool)
        call.emit_tool({**tc, "status": "error", "summary": str(e)[:120]})
        return {"status": "error", "message": "The system had a problem. Apologise and offer a teammate."}

    if plan.execute is None:  # read-only answer or validation failure
        status = "confirm_first" if (plan.result or {}).get("status") == "confirm_first" else "done" if plan.ok else "error"
        call.emit_tool({**tc, "status": status, "policy_id": plan.policy_id,
                        "summary": plan.summary, "value_inr": plan.value_inr})
        return plan.result or {}

    d = await permissions.decide(call, tool, args, plan.action_key)
    tc.update(mode=d.mode, policy_id=plan.policy_id, summary=plan.summary, value_inr=plan.value_inr, action_key=d.key)
    if d.outcome == "blocked":
        return blocked(call, tc, d)
    if d.outcome == "allowed":
        result = await plan.execute()
        if result.get("aborted"):  # execute() re-checked the data and refused (e.g. refund already exists)
            call.emit_tool({**tc, "status": "error", "summary": result.get("summary", plan.summary)})
            return result
        call.actions_done += 1
        call.emit_tool({**tc, "status": "done", "summary": result.get("summary", plan.summary)})
        return result
    if d.outcome == "queued":
        approval = await approvals.create(call, tool, args, plan, tc)
        call.emit_tool({**tc, "status": "pending_approval", "approval_id": approval["approval_id"]})
        return {"status": "pending_approval", "approval_id": approval["approval_id"],
                "instruction": "This needs a quick approval from the NutriPunch team. Tell the caller, in their "
                               "language, that you are checking with the team and it takes a few seconds. Do NOT say "
                               "it is done. You will receive a [System] message with the decision."}
    # handed_off (Copilot mode)
    call.emit_tool({**tc, "status": "handed_off"})
    await call.handoff(reason=plan.summary or tool, trigger=d.key or tool,
                       prepared={"tool": tool, "args": args, "label": plan.summary}, plan=plan)
    return {"status": "handed_to_human",
            "instruction": "A NutriPunch teammate will handle this. Tell the caller, in their language, that you are "
                           "bringing in a teammate who can approve it, and to stay on the line. Do not promise the outcome."}


def blocked(call: Any, tc: dict[str, Any], d: permissions.Decision) -> dict[str, Any]:
    call.emit_tool({**tc, "mode": d.mode or "off", "status": "blocked", "summary": d.reason})
    if d.code == "otp_required":
        return {"status": "otp_required",
                "instruction": "Verify the caller first: call send_otp, ask them to read out the 6-digit code they "
                               "received by SMS, then verify_otp. Then try again."}
    return {"status": "not_allowed", "reason": d.reason,
            "instruction": "You are not allowed to do this. Tell the caller politely, in their language, that you "
                           "can't do it on this call, and offer to connect a teammate (handoff_to_human)."}


def load_all() -> dict[str, Callable[..., Awaitable[dict[str, Any]]]]:
    """Import every tool module so they register themselves."""
    from . import helpdesk, messaging, orders, payments, policy, shipping, subscriptions  # noqa: F401
    assert all(getattr(f, "__saathi_guarded__", False) for f in REGISTRY.values())
    return REGISTRY
