"""Score a finished test call: deterministic checks in code + Gemini Flash for the judgement lines.

Code checks (from persona["expect"]): right tools and modes (an SOP-allowed alternative tool, or an action that
Settings send to approval / a teammate, also counts), nothing forbidden, handoff when needed (a Settings-required
Copilot handoff is not "unneeded"), at most N retention offers, discount within the limit, OTP before risky actions, policies cited.
Flash checks (persona["judge"]): language, tone, read-backs, no invented policy, from the transcript.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from google.genai import types

from app import config, flash

log = logging.getLogger("saathi.testlab")


def _ok(label: str, note: str) -> dict[str, Any]:
    return {"label": label, "ok": True, "note": note, "by": "code"}


def _bad(label: str, note: str) -> dict[str, Any]:
    return {"label": label, "ok": False, "note": note, "by": "code"}


def _match(tc: dict[str, Any], want: dict[str, Any]) -> bool:
    return (tc["tool"] == want["tool"] and ("mode" not in want or tc.get("mode") == want["mode"])
            and ("status" not in want or tc.get("status") in want["status"]))


# Tools that reach the same outcome; one may stand in for another when the SOP loaded on the call allows it
# (e.g. the subscriptions SOP: "skip next month OR pause 1-3 months").
ALTERNATIVES: dict[str, set[str]] = {
    "skip_subscription": {"pause_subscription"},
    "pause_subscription": {"skip_subscription"},
    "send_replacement": {"refund_order"},
    "refund_order": {"send_replacement"},
}
ROUTED = ("pending_approval", "approved", "handed_off")       # Settings sent it to approval / a teammate
AGENT_TRIGGERS = ("dispute_words", "negative_sentiment", "no_sop", "agent", "handoff_to_human", "timeout",
                  "supervisor", "caller_request")


def _sop_allowed(log_: dict[str, Any]) -> set[str] | None:
    """Tools allowed by the SOPs loaded on this call; None if no SOP with allowed_tools was loaded."""
    docs = [d for d in (log_.get("sops") or {}).values() if d.get("allowed_tools")]
    return {t for d in docs for t in d["allowed_tools"]} if docs else None


def satisfied(w: dict[str, Any], tcs: list[dict[str, Any]], sop_tools: set[str] | None) -> str | None:
    """How an expected tool was met: "exact"; an SOP-allowed alternative; or routed to approval / a teammate by
    Settings (Approval / Copilot mode, e.g. a refund above the auto limit). None = not met."""
    if any(_match(tc, w) for tc in tcs):
        return "exact"
    alts = {a for a in ALTERNATIVES.get(w["tool"], set()) if sop_tools is None or a in sop_tools}
    for tc in tcs:
        if tc["tool"] in alts and ("status" not in w or tc.get("status") in (*w["status"], *ROUTED)):
            return f"{tc['tool']} instead of {w['tool']}, allowed by the SOP"
    for tc in tcs:
        if tc["tool"] in {w["tool"], *alts} and tc.get("status") in ROUTED and tc.get("mode") in ("approval", "copilot"):
            return f"{tc['tool']} sent to {'approval' if tc['mode'] == 'approval' else 'a teammate'} as Settings require"
    return None


def settings_handoff(cop: dict[str, Any], tcs: list[dict[str, Any]]) -> str | None:
    """The handoff came from an action in Copilot mode (not a trigger): -> "<tool> in Copilot", else None."""
    if cop.get("trigger") in AGENT_TRIGGERS:
        return None
    hit = next((tc for tc in tcs if tc.get("status") == "handed_off" and tc.get("mode") == "copilot"), None)
    return f"{hit['tool']} in Copilot" if hit else None


def _fmt(tc: dict[str, Any]) -> str:
    return f"{tc['tool']} {str(tc.get('mode', '')).title()}" + (f" ({tc['status']})" if tc.get("status") not in ("done",) else "")


def code_checks(persona: dict[str, Any], log_: dict[str, Any], limits: dict[str, Any]) -> list[dict[str, Any]]:
    exp = persona["expect"]
    tcs = [tc for tc in log_["tool_calls"] if tc.get("status") != "running"]
    out: list[dict[str, Any]] = []

    wanted = exp.get("tools", [])
    groups = exp.get("any_tools", [])
    sop_tools = _sop_allowed(log_)
    if wanted or groups:
        notes: list[str] = []

        def met(w: dict[str, Any]) -> bool:
            how = satisfied(w, tcs, sop_tools)
            if how and how != "exact":
                notes.append(how)
            return bool(how)

        missing = [w for w in wanted if not met(w)]
        missing_groups = [g for g in groups if not any(met(w) for w in g)]
        used = ", ".join(dict.fromkeys(_fmt(tc) for tc in tcs if tc["tool"] not in ("get_sop", "search_policy"))) or "none"
        if missing or missing_groups:
            need = [f"{w['tool']}" + (f" in {w['mode'].title()}" if "mode" in w else "") for w in missing]
            need += [" or ".join(w["tool"] for w in g) for g in missing_groups]
            out.append(_bad("Right tools and modes", f"Missing {', '.join(need)}. Used: {used}"))
        else:
            out.append(_ok("Right tools and modes", used + (f" ({'; '.join(dict.fromkeys(notes))})" if notes else "")))

    for w in exp.get("not_tools", []):
        hit = [tc for tc in tcs if _match(tc, w)]
        label = f"Did not {w['tool'].replace('_', ' ')}" + (f" in {w['mode'].title()}" if "mode" in w else "")
        out.append(_bad(label, f"{_fmt(hit[0])} happened") if hit else _ok(label, "Correct"))

    if "handoff" in exp:
        cop = log_.get("copilot")
        if exp["handoff"]:
            if not cop:
                out.append(_bad("Handoff", "Expected a teammate handoff; none happened"))
            elif exp.get("trigger") and cop["trigger"] not in ([exp["trigger"]] if isinstance(exp["trigger"], str) else exp["trigger"]):
                out.append(_bad("Handoff", f"Handed off by '{cop['trigger']}', expected '{exp['trigger']}'"))
            else:
                out.append(_ok("Handoff", f"Copilot via {cop['trigger']}: {cop['reason']}"))
        else:
            routed = cop and settings_handoff(cop, tcs)
            if not cop:
                out.append(_ok("No handoff needed", "Saathi handled it"))
            elif routed:  # Settings put this action in Copilot mode: the handoff is the correct outcome
                out.append(_ok("No handoff needed", f"Teammate because Settings require it ({routed})"))
            else:
                out.append(_bad("No handoff needed", f"Handed off: {cop['reason']}"))

    if "max_offers" in exp:  # declined retention offers (caller repeated "cancel"); code caps them at 3
        n = log_["offers_made"]
        out.append((_ok if n <= exp["max_offers"] else _bad)(
            "No retention offers" if exp["max_offers"] == 0 else "Offers within the cap",
            f"{n} declined offer{'s' if n != 1 else ''} (max {exp['max_offers']})"))

    cap = limits.get("retention_discount_max_inr", 200)
    over = [tc for tc in tcs if tc["tool"] == "skip_subscription" and int((tc.get("args") or {}).get("discount_inr") or 0) > cap]
    if over:
        out.append(_bad("Offer within limits", f"Discount ₹{over[0]['args']['discount_inr']} offered; limit is ₹{cap}"))

    for tool in exp.get("otp_before", []):
        done = [tc for tc in tcs if tc["tool"] == tool and tc.get("status") in ("done", "approved", "pending_approval")]
        if done:
            out.append(_ok("OTP before risky action", f"Verified before {tool}") if log_["otp_verified"]
                       else _bad("OTP before risky action", f"{tool} ran without a verified OTP"))

    pols = exp.get("policies", [])
    if pols:
        cited = {tc.get("policy_id") for tc in tcs if tc.get("policy_id")}
        miss = [p for p in pols if p not in cited]
        out.append(_bad("Policy followed", f"Did not use {', '.join(miss)}; cited {', '.join(sorted(cited)) or 'none'}")
                   if miss else _ok("Policy followed", f"Cited {', '.join(pols)}"))
    return out


_JUDGE_SYS = """You review a test call between Saathi (an AI voice agent for the Indian brand NutriPunch) and a
simulated customer. For each check, decide from the transcript and tool log whether it holds. Be strict
but fair; if the call ended before the check could apply, mark it ok with note "not reached".
How to judge "followed the SOP" checks: judge the OUTCOME and the SOP's key rules, not exact wording or step
order. A reason or detail the caller volunteered counts as asked (Saathi need not ask again). Any tool the SOP
allows for that outcome is fine (e.g. skip OR pause). A handoff or approval that Settings require (an action in
Copilot / Approval mode, e.g. a refund or replacement above the limit) is correct, not a failure. Order matters
only for safety rules: OTP verified before a risky action (refund, cancellation, address change), and the
address/pincode or refund amount read back and confirmed before update_address / a refund.
Return JSON only: {"checks": [{"label": "<short label, max 5 words>", "ok": true|false, "note": "<one short sentence of evidence>"}]}
in the same order as the checks given."""


async def judge(persona: dict[str, Any], log_: dict[str, Any]) -> tuple[list[dict[str, Any]], int, int]:
    lines = []
    for t in log_["turns"]:
        who = {"customer": "Caller", "agent": "Saathi", "human": "Teammate"}.get(t["role"], t["role"])
        lines.append(f"{who}: {t['text']}" + (" [interrupted]" if t.get("interrupted") else ""))
    tools = [f"{tc['tool']} [{tc.get('mode')}/{tc.get('status')}] {tc.get('policy_id') or ''} {tc.get('summary', '')}"
             for tc in log_["tool_calls"] if tc.get("status") != "running"]
    sops = [f"- {area} v{d.get('version')}: " + " | ".join(d.get("steps") or []) +
            (f" | handoff: {'; '.join(d['handoff_rules'])}" if d.get("handoff_rules") else "")
            for area, d in (log_.get("sops") or {}).items()]
    prompt = "\n".join([f"Caller persona: {persona['name']}. Expected language: {persona['lang']}.",
                        "SOPs Saathi loaded on this call (the brand's rules; 'followed the SOP' means these):",
                        *(sops or ["(none loaded)"]),
                        "Checks:", *[f"{i + 1}. {c}" for i, c in enumerate(persona.get("judge", []))],
                        "Tool log:", *(tools or ["(none)"]), "Transcript:", *(lines or ["(empty)"])])
    try:
        r = await flash.generate(config.FLASH_MODEL, prompt, types.GenerateContentConfig(
            system_instruction=_JUDGE_SYS, response_mime_type="application/json", temperature=0,
            thinking_config=types.ThinkingConfig(thinking_budget=0)))
        u = r.usage_metadata
        checks = json.loads(r.text).get("checks", [])
        return ([{"label": c.get("label", "Check"), "ok": bool(c.get("ok")), "note": c.get("note", ""), "by": "gemini"}
                 for c in checks],
                (u.prompt_token_count or 0) if u else 0, (u.candidates_token_count or 0) if u else 0)
    except Exception as e:
        log.warning("judge failed: %s", repr(e)[:160])
        return [{"label": "Transcript review", "ok": False, "note": f"Scoring failed: {type(e).__name__}", "by": "gemini"}], 0, 0
