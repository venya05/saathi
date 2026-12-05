"""Knowledge: search_policy (cite the ID) and get_sop (load only the SOP needed)."""
from __future__ import annotations

import re

from google.adk.tools import ToolContext

from .. import store, triggers
from . import Plan, call_of, saathi_tool

_SYNONYMS = {
    "address": "address change shift move pincode", "refund": "refund money back damaged", "damaged": "damaged tampered broken",
    "return": "return exchange pickup", "cancel": "cancellation cancel subscription", "skip": "skip pause subscription",
    "cod": "cod cash delivery", "upi": "upi payment link", "delivery": "delivery times tracking", "late": "delivery times",
    "charge": "charges pre-debit", "track": "tracking shipped",
}


def _tokens(s: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", s.lower()))


@saathi_tool("search_policy")
async def search_policy(tool_context: ToolContext, query: str) -> Plan:
    """Find NutriPunch policy text for a question. Always mention the policy ID you relied on.

    Args:
        query: A few English keywords, e.g. "address change after packing" or "damaged item refund".
    """
    call_of(tool_context)
    q = _tokens(query)
    for k, more in _SYNONYMS.items():
        if k in q:
            q |= _tokens(more)
    scored = []
    for p in await store.all_policies():
        words = _tokens(p["title"] + " " + p["text"])
        score = len(q & words) + 3 * len(q & _tokens(p["title"])) + (10 if p["id"].lower() in query.lower() else 0)
        scored.append((score, p))
    scored.sort(key=lambda x: -x[0])
    top = [p for s, p in scored[:2] if s > 0]
    if not top:
        return Plan(result={"found": False, "message": "No matching policy. Do not guess; offer a teammate."},
                    summary="No policy found")
    return Plan(result={"found": True, "policies": top}, policy_id=top[0]["id"], summary=f"{top[0]['id']} · {top[0]['title']}")


@saathi_tool("get_sop")
async def get_sop(tool_context: ToolContext, area: str) -> Plan:
    """Load the standard operating procedure for the caller's request before acting on it.

    Args:
        area: The SOP area id from the list in your instructions, e.g. "address" or "refunds".
    """
    call = call_of(tool_context)
    key = area.strip().lower()
    sop = call.sop_overrides.get(key)  # Test Call Lab: the draft under test
    if sop is None:
        sop = await store.get_doc("sops", key)
        if sop and sop.get("status", "live") != "live":  # only the live version; drafts never reach a call
            sop = None
    if not sop:
        call.no_sop_hits += 1
        await triggers.on_no_sop(call, area)
        areas = sorted({x["area"] for x in await store.live_sops()} | set(call.sop_overrides))
        return Plan(result={"found": False, "areas": areas,
                            "instruction": "There is no SOP for this request, so a NutriPunch teammate will handle it. "
                                           "Do not improvise. Tell the caller, in their language, in one sentence, that "
                                           "you are bringing in a teammate who can help, and to stay on the line."},
                    summary=f"No SOP for '{area}' · teammate", ok=False)
    call.sops_loaded.add(sop["area"])
    if isinstance(getattr(call, "sop_docs", None), dict):  # what the agent was told (Test Call Lab judge reads it)
        call.sop_docs[sop["area"]] = {k: sop.get(k) for k in ("version", "steps", "handoff_rules", "allowed_tools")}
    return Plan(result=sop, summary=f"SOP: {sop['area']}")
