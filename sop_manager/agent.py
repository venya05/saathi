"""SOP Manager (FR8): agents and managers train Saathi by talking to it, in any language.

An ADK agent on Gemini Flash. It reads SOPs, Settings and policies, asks when unclear, saves DRAFT versions
only, runs Test Call Lab on a draft, and publishes / rolls back only when asked. All the rules live in
backend/app/sops.py (tests before publish, never more permission than Settings, manager approval), so the
agent cannot talk its way past them.

The same agent runs behind the console's Train Saathi panel (/ws/sop, sop_manager/chat.py) and, later,
registered in the Gemini Enterprise app (via="gemini_enterprise").
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from google.adk.agents import Agent
from google.adk.models import Gemini
from google.adk.tools import ToolContext
from google.genai import types

from app import config, sops, store

Emit = Callable[[dict[str, Any]], Awaitable[None]]


async def _no_emit(_: dict[str, Any]) -> None: ...


@dataclass
class Ctx:
    """Who is talking to the SOP Manager and where its events go (one per chat)."""
    by: str = "Manager"
    role: str = "agent"
    via: str = "console"
    area: str | None = None                 # SOP open in the editor, if any
    emit: Emit = _no_emit
    request_text: str = ""                  # what the user asked since the last save (for the audit trail)
    thread: list[str] = field(default_factory=list)
    proposal: dict[str, Any] | None = None  # last propose_sop_change, waiting for save_draft_version
    on_test_event: Callable[[str, int, dict[str, Any]], Awaitable[None]] | None = None
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])


CTX: dict[str, Ctx] = {}


def ctx_of(tc: ToolContext) -> Ctx:
    cid = tc.state.get("ctx_id")
    if cid not in CTX:
        CTX[cid] = Ctx(via="gemini_enterprise", role="manager")
    return CTX[cid]


def _brief(v: dict[str, Any] | None) -> dict[str, Any] | None:
    if not v:
        return None
    return {k: v.get(k) for k in ("version", "status", "title", "group", "when_to_use", "steps", "allowed_tools",
                                  "handoff_rules", "policies", "last_test", "published_at")}


# ---------------------------------------------------------------- tools
async def list_sops(tool_context: ToolContext) -> dict[str, Any]:
    """List every SOP: area id, title, group, live version and open draft version."""
    return {"sops": await sops.list_rows()}


async def read_sop(tool_context: ToolContext, area: str) -> dict[str, Any]:
    """Read one SOP: its live version, open draft (if any) and version history.

    Args:
        area: SOP area id, e.g. "refunds" or "damaged_item_partial_refund".
    """
    try:
        d = await sops.detail(area)
    except sops.SopError as e:
        return {"error": e.code, "message": e.message}
    return {"area": area, "live": _brief(d["live"]), "draft": _brief(d["draft"]),
            "history": [{k: h.get(k) for k in ("version", "status", "created_by", "request_text")} for h in d["history"][:6]]}


async def read_settings(tool_context: ToolContext) -> dict[str, Any]:
    """Read the brand's Settings: each action's mode (auto / approval / copilot / off), limits, which apps are
    connected, and the policy list. An SOP can never grant more than these allow."""
    cfg = await store.config_snapshot()
    lim = cfg["limits"]
    return {
        "actions": [{"key": r["key"], "label": r["label"], "tool": r.get("tool"), "mode": r["mode"]}
                    for r in cfg["settings"].values() if r.get("visible", True)],
        "limits": {k: lim.get(k) for k in ("refund_auto_max_inr", "retention_discount_max_inr", "cod_max_inr",
                                           "otp_required_for", "sop_publish_requires_manager")},
        "apps": [{"name": i["name"], "connected": i.get("connected", True), "tools": i.get("tools", [])}
                 for i in cfg["integrations"].values()],
        "policies": [{"id": p["id"], "title": p["title"], "text": p["text"]} for p in await store.all_policies()],
    }


async def propose_sop_change(tool_context: ToolContext, area: str, steps: list[str], title: str = "",
                             when_to_use: str = "", allowed_tools: list[str] | None = None,
                             handoff_rules: list[str] | None = None, policies: list[str] | None = None,
                             group: str = "", new_sop: bool = False) -> dict[str, Any]:
    """Prepare a change to an SOP and get the before/after diff plus conflicts with Settings and policies.
    Nothing is saved. Give the COMPLETE new list of steps (unchanged steps included, in order).

    Args:
        area: SOP area id to change (or a new snake_case id when new_sop is true).
        steps: The full new list of steps: short imperative lines naming the tools used.
        title: New title; empty keeps the current one.
        when_to_use: When Saathi should use this SOP; empty keeps the current one.
        allowed_tools: Full list of tools the SOP may use; omit to keep the current list.
        handoff_rules: Full list of handoff rules; omit to keep the current list.
        policies: Policy ids the SOP relies on; omit to keep the current list.
        group: Orders | Subscriptions | Returns and refunds | Sales (new SOPs).
        new_sop: True to create a brand-new SOP.
    """
    ctx = ctx_of(tool_context)
    inp = {"title": title or None, "when_to_use": when_to_use or None, "steps": steps, "allowed_tools": allowed_tools,
           "handoff_rules": handoff_rules, "policies": policies, "group": group or None}
    if new_sop:
        area = sops.slug(area or title)
        if await sops.versions(area):
            return {"error": "exists", "message": f"An SOP '{area}' already exists; change it instead."}
        base = None
    else:
        try:
            d = await sops.detail(area)
        except sops.SopError as e:
            return {"error": e.code, "message": e.message}
        base = d["draft"] or d["live"]
    try:
        body = sops._clean(inp, base)
    except sops.SopError as e:
        return {"error": e.code, "message": e.message}
    doc = {**body, "area": area, "version": None}
    live = None if new_sop else (await sops.detail(area))["live"]
    diff = sops.diff(live, doc)
    cs = await sops.conflicts(doc)
    ctx.proposal = {"area": area, "input": body, "new_sop": new_sop}
    return {"area": area, "diff": {"steps": [s for s in diff["steps"] if s["op"] != "same"], "fields": diff["fields"]},
            "conflicts": cs, "can_save": not any(c["blocking"] for c in cs)}


async def save_draft_version(tool_context: ToolContext) -> dict[str, Any]:
    """Save the last proposed change as a DRAFT version. The live SOP is untouched; calls keep using it."""
    ctx = ctx_of(tool_context)
    p = ctx.proposal
    if not p:
        return {"error": "no_proposal", "message": "Call propose_sop_change first."}
    try:
        if p["new_sop"]:
            r = await sops.create({**p["input"], "area": p["area"]}, f"sop_manager:{ctx.by}", ctx.role, "sop_manager",
                                  ctx.request_text, ctx.via)
        else:
            r = await sops.save_draft(p["area"], p["input"], f"sop_manager:{ctx.by}", ctx.role, "sop_manager",
                                      ctx.request_text, ctx.via)
    except sops.SopError as e:
        return {"error": e.code, "message": e.message}
    ctx.proposal = None
    ctx.thread.clear()
    ctx.area = p["area"]
    await ctx.emit({"type": "draft", "area": p["area"], "diff": r["diff"], "conflicts": r["conflicts"]})
    await emit_versions(ctx, p["area"])
    live = (await sops.detail(p["area"]))["live"]
    return {"saved": True, "area": p["area"], "draft_version": r["draft"]["version"],
            "live_version": live["version"] if live else None,
            "blocking_conflicts": [c["message"] for c in r["conflicts"] if c["blocking"]]}


async def run_draft_tests(tool_context: ToolContext, area: str, version: int = 0) -> dict[str, Any]:
    """Run Test Call Lab on a DRAFT version (personas related to the SOP + regression personas, tools in
    dry-run, text engine). Returns at once; results stream into the chat as each test call finishes.

    Args:
        area: SOP area id.
        version: Draft version number; 0 = the open draft.
    """
    ctx = ctx_of(tool_context)
    return await start_tests(ctx, area, version or None)


async def publish_draft(tool_context: ToolContext, area: str, version: int = 0, override: bool = False,
                        note: str = "") -> dict[str, Any]:
    """Publish a draft so Saathi uses it from the next call. Only when the user asks to publish. Normally needs a
    passing test run on this exact version; no blocking conflicts; a manager if Settings require one.

    Args:
        area: SOP area id.
        version: Draft version number; 0 = the open draft.
        override: True only when the user explicitly says to publish anyway although tests failed or weren't run
            ("publish anyway", "phir bhi publish karo").
        note: With override: why, in the user's words (stored in the audit log).
    """
    ctx = ctx_of(tool_context)
    return await do_publish(ctx, area, version or None, override=override, note=note)


async def rollback_sop(tool_context: ToolContext, area: str, to_version: int = 0) -> dict[str, Any]:
    """Undo: discard the open draft if there is one, otherwise make the previous live version live again.
    With to_version, make that earlier published version live.

    Args:
        area: SOP area id.
        to_version: A previously published version; 0 = undo the last change.
    """
    ctx = ctx_of(tool_context)
    return await do_undo(ctx, area, to_version or None)


# ---------------------------------------------------------------- shared actions (tools + direct buttons)
async def emit_versions(ctx: Ctx, area: str) -> None:
    try:
        d = await sops.detail(area)
        await ctx.emit({"type": "versions", "area": area, "history": d["history"]})
    except sops.SopError:
        pass


async def start_tests(ctx: Ctx, area: str, version: int | None) -> dict[str, Any]:
    from app.sop_api import start_test
    try:
        if version is None:
            d = await sops.detail(area)
            if not d["draft"]:
                return {"error": "no_draft", "message": f"'{area}' has no open draft to test."}
            version = d["draft"]["version"]
        v = int(version)

        async def on_event(ev: dict[str, Any]) -> None:
            if ctx.on_test_event:
                await ctx.on_test_event(area, v, ev)

        r = await start_test(area, v, f"sop_manager:{ctx.by}", ctx.role, ctx.via, on_event=on_event)
    except (sops.SopError, ValueError) as e:
        return {"error": getattr(e, "code", "error"), "message": getattr(e, "message", str(e))}
    await ctx.emit({"type": "test_run", "run_id": r["run_id"], "area": area, "version": v, "status": "running", "results": []})
    return {"started": True, "run_id": r["run_id"], "version": v, "test_calls": len(r["persona_ids"]),
            "note": "Results appear in the panel as each test call finishes (about a minute)."}


async def do_publish(ctx: Ctx, area: str, version: int | None, override: bool = False, note: str = "") -> dict[str, Any]:
    try:
        if version is None:
            d = await sops.detail(area)
            if not d["draft"]:
                return {"error": "no_draft", "message": f"'{area}' has no open draft to publish."}
            version = d["draft"]["version"]
        if override and not note.strip():
            note = "Published anyway from Train Saathi"
        p = await sops.publish(area, int(version), ctx.by, ctx.role, ctx.via, note=note, override=override)
    except sops.SopError as e:
        return {"error": e.code, "message": e.message, **e.extra}
    await ctx.emit({"type": "published", "area": area, "version": p["version"], "published_at": p["published_at"],
                    "note": "Saathi uses this from the next call", "override": p.get("published_with_override", False),
                    "tests_label": p.get("tests_label"), "override_note": p.get("override_note")})
    await emit_versions(ctx, area)
    return {"published": True, "area": area, "version": p["version"], "title": p["title"],
            "override": p.get("published_with_override", False), "tests": p.get("tests_label")}


async def do_undo(ctx: Ctx, area: str, to_version: int | None) -> dict[str, Any]:
    try:
        if to_version:
            r = await sops.rollback(area, ctx.by, ctx.role, ctx.via, to_version)
            res = {"undone": "publish", "live_version": r["live"]["version"], "discarded_version": r["discarded_version"]}
        else:
            res = await sops.undo(area, ctx.by, ctx.role, ctx.via)
    except sops.SopError as e:
        return {"error": e.code, "message": e.message}
    if res["undone"] == "publish":
        await ctx.emit({"type": "rolled_back", "area": area, "live_version": res["live_version"],
                        "discarded_version": res["discarded_version"]})
    elif res.get("removed"):  # a never-published SOP: nothing is left
        await ctx.emit({"type": "removed", "area": area, "discarded_version": res["discarded_version"]})
    else:
        await ctx.emit({"type": "draft_discarded", "area": area, "discarded_version": res["discarded_version"]})
    await emit_versions(ctx, area)
    return res


TOOLS = [list_sops, read_sop, read_settings, propose_sop_change, save_draft_version, run_draft_tests, publish_draft,
         rollback_sop]

INSTRUCTION = """You are the SOP Manager for Saathi, the AI voice agent of NutriPunch (an Indian nutrition brand).
Support agents and managers talk to you, by voice or text, in any language (Hinglish, Hindi, Tamil-English,
English), to change how Saathi handles calls. You edit Saathi's SOPs (standard operating procedures).

Reply in the language and script the user wrote in, in 1-3 short sentences. Plain text, no markdown.
{context}

How to work:
1. Work out which SOP the request changes (list_sops, read_sop). If the SOP open in the editor fits, use it.
   Call read_settings before changing anything that involves an action (refund, replacement, address, cancel...).
2. If the request is ambiguous (which SOP, an amount, a condition) or it asks for more than Settings allow,
   ask ONE short clarifying question and stop. Settings always win: an SOP can never make an Approval or
   Copilot action Auto, use an Off action, or skip the OTP. Say so plainly and offer to keep the Settings mode.
   Flag a clash with a policy the same way.
3. Otherwise call propose_sop_change with the complete new step list: copy unchanged steps word for word,
   change or add only what the user asked, short imperative lines that name the tools (e.g. "Under ₹500: send a replacement
   with send_replacement (Approval mode, as in Settings)"). Add any new tool to allowed_tools.
   If can_save is false, explain the blocking conflict and ask how to proceed. If true, call save_draft_version
   straight away (drafts never reach callers), then tell the user it is saved as Draft vN, live vM is unchanged,
   and ask whether to run the tests.
4. Run tests (run_draft_tests) only when asked or when the user agrees. Tests run in the background; say they
   have started. Never invent results.
5. Publish (publish_draft) only when the user clearly asks. If it fails (tests_required, needs_manager,
   conflict), explain in one sentence what is needed; for tests_required say how many tests passed and offer
   "publish anyway". If the user then says "publish anyway" (or the same in their language), call publish_draft
   with override=true and a short note in their words, and reply in one line naming the failing or missing
   tests, e.g. "Published v3 with 2 of 3 tests passing (failed: Damaged multivitamin). Say undo to roll back."
6. "Undo", "rollback", "wapas karo" -> rollback_sop.
Never ask for or store card numbers, UPI PINs or customer data. You cannot change Settings; tell the user to
change modes on the Settings page.

When a short choice helps, end your reply with one line exactly like:
OPTIONS: <option 1> | <option 2>
(at most 3 options, in the user's language, e.g. "OPTIONS: Run the tests" or "OPTIONS: Haan, approval rehne do | Make it Auto").
"""


def build_agent(context: str = "", model: Any = None) -> Agent:
    model = model or Gemini(model=config.FLASH_MODEL, client_kwargs={"location": "global"},
                            retry_options=types.HttpRetryOptions(attempts=4, initial_delay=1.0, max_delay=8.0))
    return Agent(name="sop_manager", model=model, instruction=INSTRUCTION.replace("{context}", context),
                 tools=TOOLS, generate_content_config=types.GenerateContentConfig(temperature=0.2))


root_agent = build_agent()  # for Agent Runtime / Gemini Enterprise (deploy on 4 Dec, after approval)
