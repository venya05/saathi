"""GET /api/dashboard: tiles and panels from Firestore `calls` (one record per finished call, written by
LiveCall.close; synthetic past calls use the same shape) and `audit` (approvals). Test Call Lab calls
are never written to `calls`, so they never count here.
"""
from __future__ import annotations

import statistics
import time
from collections import Counter
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from google.cloud.firestore_v1.base_query import FieldFilter

from . import store

IST = ZoneInfo("Asia/Kolkata")
# ₹ per $1: the rate Google applied to this project's credit (₹9,523 = $100); the frontend uses the same.
INR_PER_USD = 95.23
# What a resolved call costs with a human agent (salary + overheads, per resolved call). Settings -> limits
# `human_cost_per_resolved_inr` overrides it.
HUMAN_COST_PER_RESOLVED_INR = 60
REPEAT_WINDOW_DAYS = 7  # same customer, same reason, again within this many days = a repeat call
RANGES = {"today": None, "7d": 7, "30d": 30}
RANGE_WORDS = {"today": "today's {n} calls", "7d": "{n} calls in the last 7 days", "30d": "{n} calls in the last 30 days"}

REASON_LABELS = {
    "where_is_my_order": "Where is my order", "subscription": "Subscription skip or cancel",
    "return": "Return or exchange", "address_change": "Address change", "refund": "Refund or replacement",
    "new_order": "New order", "other": "Other",
}
LANG_LABELS = {"hinglish": "Hinglish", "hindi": "Hindi", "tamil-english": "Tamil-English", "tamil": "Tamil",
               "telugu": "Telugu", "marathi": "Marathi", "bengali": "Bengali", "english": "English"}
RETENTION_LABELS = {
    "too_much_product": "Too much product", "too_expensive": "Too expensive", "not_working": "Not working for them",
    "forgot_charge": "Forgot the charge", "medical_or_hardship": "Medical or hardship", "other": "Other",
}


def ist_date(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, IST).strftime("%Y-%m-%d")


def cutoff_ms(range_: str, now: float | None = None) -> int:
    now_dt = datetime.fromtimestamp(now if now is not None else time.time(), IST)
    days = RANGES[range_]
    start = now_dt.replace(hour=0, minute=0, second=0, microsecond=0) if days is None else now_dt - timedelta(days=days)
    return int(start.timestamp() * 1000)


def _outcome_label(c: dict[str, Any]) -> str:
    """Short outcome for the Recent calls table (the frontend colours resolved/saved/placed/escalated)."""
    kinds = {o["kind"]: o for o in c.get("outcomes") or []}
    if c.get("outcome") == "handed_off" and c.get("handled_by") == "copilot":
        return "escalated"
    if "saved" in kinds:
        return f"Saved ₹{int(kinds['saved'].get('value_inr') or 0):,}"
    if "cancelled" in kinds:
        return "cancelled"
    if any(t.startswith("create_cod_order:") and t.endswith(":done") for t in c.get("tools") or []):
        return "order_placed"
    return c.get("outcome") or "resolved"


def is_sample(c: dict[str, Any]) -> bool:
    """Seeded / synthetic history (the 74 seed calls), not a real call."""
    return bool(c.get("is_sample") or c.get("synthetic") or c.get("source") == "seed")


def is_resolved(c: dict[str, Any]) -> bool:
    """The caller's request was completed on the call: by Saathi, or by Saathi after a teammate handed it back.
    A call left with a person (handed_off), dropped (abandoned) or where nothing was handled (no_action) is not."""
    return c.get("outcome") == "resolved" or c.get("handled_by") == "copilot_ai"


def is_human_finished(c: dict[str, Any]) -> bool:
    """A teammate took the call and finished it (Copilot, never handed back). Not abandoned calls."""
    return c.get("handled_by") == "copilot" and c.get("outcome") != "abandoned"


def mark_repeats(records: list[dict[str, Any]]) -> dict[str, bool]:
    """call_id -> True if the same customer called about the same reason in the REPEAT_WINDOW_DAYS before it
    (they had to call back: the first call didn't settle it)."""
    out: dict[str, bool] = {}
    last: dict[tuple[str, str], int] = {}
    for c in sorted(records, key=lambda c: c.get("started_at") or 0):
        cid, t = c.get("customer_id"), int(c.get("started_at") or 0)
        key = (cid, c.get("reason_key") or "other")
        out[c["call_id"]] = bool(cid) and key in last and t - last[key] <= REPEAT_WINDOW_DAYS * 86_400_000
        if cid:
            last[key] = t
    return out


def call_money(c: dict[str, Any]) -> dict[str, Any]:
    outs = c.get("outcomes") or []
    cost = float(c.get("cost_usd") or 0)
    return {"cost_usd": round(cost, 4), "cost_inr": round(cost * INR_PER_USD, 2),
            "revenue_saved_inr": sum(int(o.get("value_inr") or 0) for o in outs if o["kind"] == "saved"),
            "upsell_inr": sum(int(o.get("value_inr") or 0) for o in outs if o["kind"] == "upsell")}


def build(records: list[dict[str, Any]], approvals: int | None, range_: str, history: list[dict[str, Any]] | None = None,
          human_cost_inr: float = HUMAN_COST_PER_RESOLVED_INR) -> dict[str, Any]:
    """`history`: records + the REPEAT_WINDOW_DAYS before the range (to spot repeat calls at its start)."""
    n = len(records)
    repeats = mark_repeats(history if history is not None else records)
    money = {c["call_id"]: call_money(c) for c in records}
    resolved = [c for c in records if is_resolved(c)]
    total_usd = sum(m["cost_usd"] for m in money.values())
    # ROI honesty (6 Dec): a call a person finished (left with the teammate) also costs that person's time, so
    # cost per resolved call = (Gemini cost of ALL calls + human cost of person-finished calls) / resolved calls.
    human_finished = [c for c in records if is_human_finished(c)]
    human_total_inr = len(human_finished) * human_cost_inr
    total_inr = total_usd * INR_PER_USD + human_total_inr
    per_resolved_inr = total_inr / len(resolved) if resolved else None
    per_resolved_usd = per_resolved_inr / INR_PER_USD if per_resolved_inr is not None else None
    by_ai = [c for c in records if c.get("handled_by") in ("ai", "ai_approval") and c.get("outcome") == "resolved"]
    ai_only_usd = sum(money[c["call_id"]]["cost_usd"] for c in by_ai)
    ai_only_per_resolved_inr = round(ai_only_usd * INR_PER_USD / len(by_ai), 2) if by_ai else None
    lat = [x for c in records for x in (c.get("latencies") or ([c["median_latency_ms"]] if c.get("median_latency_ms") else []))]
    outcomes = [o for c in records for o in c.get("outcomes") or []]
    saved = [o for o in outcomes if o["kind"] == "saved"]
    cancelled = [o for o in outcomes if o["kind"] == "cancelled"]
    revenue = sum(m["revenue_saved_inr"] for m in money.values())  # retention saves only; upsells apart
    upsell = sum(m["upsell_inr"] for m in money.values())
    pct = round(100 * len(by_ai) / n) if n else 0

    reasons = Counter(c.get("reason_key") or "other" for c in records)
    langs = Counter(c.get("lang") if c.get("lang") in LANG_LABELS else "other" for c in records)
    ret_reasons = Counter(o.get("reason") or "other" for o in saved + cancelled)
    recent = sorted(records, key=lambda c: c.get("started_at") or 0, reverse=True)[:10]

    if n:
        headline = (f"Saathi resolved {len(by_ai)} of {RANGE_WORDS[range_].format(n=n)} on its own ({pct}%); "
                    "people handled the rest.")
    else:
        headline = "No calls yet in this range."
    return {
        "range": range_, "headline": headline,
        "tiles": {
            "resolved_by_ai_pct": pct, "calls": n,
            "median_latency_ms": int(statistics.median(lat)) if lat else None,
            "approvals": approvals if approvals is not None else sum(int(c.get("approvals") or 0) for c in records),
            "handoffs": sum(1 for c in records if c.get("handoff")),
            "revenue_saved_inr": revenue, "upsell_inr": upsell,
            "cost_per_call_usd": round(total_usd / n, 3) if n else 0,
            "cost_per_call_inr": round(total_usd * INR_PER_USD / n, 2) if n else 0,
            "resolution_rate_pct": round(100 * len(resolved) / n) if n else 0,
            "resolved_calls": len(resolved),
            "cost_per_resolved_call_usd": round(per_resolved_usd, 4) if per_resolved_usd is not None else None,
            "cost_per_resolved_call_inr": round(per_resolved_inr, 2) if per_resolved_inr is not None else None,
            "human_finished_calls": len(human_finished), "human_cost_inr": round(human_total_inr, 2),
            "ai_only_resolved": len(by_ai), "ai_only_cost_per_resolved_inr": ai_only_per_resolved_inr,
            "repeat_calls": sum(1 for c in records if repeats.get(c["call_id"])),
            "repeat_call_rate_pct": round(100 * sum(1 for c in records if repeats.get(c["call_id"])) / n) if n else 0,
            "sample_calls": sum(1 for c in records if is_sample(c)),
        },
        "human_comparison": {
            "human_cost_per_resolved_inr": human_cost_inr,
            "ai_cost_per_resolved_inr": round(per_resolved_inr, 2) if per_resolved_inr is not None else None,
            "saving_per_resolved_inr": round(human_cost_inr - per_resolved_inr, 2) if per_resolved_inr is not None else None,
            "ai_cost_pct_of_human": (round(100 * per_resolved_inr / human_cost_inr, 1)
                                     if per_resolved_inr is not None and human_cost_inr else None),
            "resolved_by_ai": len(by_ai),
            "ai_only_resolved": len(by_ai), "ai_only_cost_per_resolved_inr": ai_only_per_resolved_inr,
            "human_finished_calls": len(human_finished),
            "estimated_saving_inr": (round(len(by_ai) * (human_cost_inr - per_resolved_inr))
                                     if per_resolved_inr is not None else 0),
        },
        "reasons": [{"reason": k, "label": REASON_LABELS.get(k, k.replace("_", " ").capitalize()), "count": v}
                    for k, v in sorted(reasons.items(), key=lambda kv: (kv[0] == "other", -kv[1]))],
        "languages": [{"lang": k, "label": LANG_LABELS.get(k, "Other"), "count": v}
                      for k, v in sorted(langs.items(), key=lambda kv: (kv[0] == "other", -kv[1]))],
        "retention": {
            "requests": len(saved) + len(cancelled), "saved": len(saved), "cancelled": len(cancelled),
            "top_reason": RETENTION_LABELS.get(ret_reasons.most_common(1)[0][0], "Other") if ret_reasons else None,
        },
        "recent": [{"call_id": c["call_id"], "name": c.get("name", ""), "lang": c.get("lang", ""),
                    "reason": c.get("reason") or REASON_LABELS.get(c.get("reason_key") or "other", "Call"),
                    "handled_by": c.get("handled_by", "ai"), "outcome": _outcome_label(c),
                    "duration_s": int(c.get("duration_s") or 0),
                    "date": c.get("date") or ist_date(int(c.get("started_at") or 0)),
                    **money[c["call_id"]], "saved_inr": money[c["call_id"]]["revenue_saved_inr"],
                    "resolved": is_resolved(c), "repeat_call": bool(repeats.get(c["call_id"])),
                    "is_sample": is_sample(c)} for c in recent],
    }


async def get(range_: str, real_only: bool = False) -> dict[str, Any]:
    """real_only: leave the seeded sample calls (is_sample) out of every number and list."""
    since = cutoff_ms(range_)
    col = store.db().collection("calls")
    look_back = since - REPEAT_WINDOW_DAYS * 86_400_000
    history = [d.to_dict() async for d in col.where(filter=FieldFilter("started_at", ">=", look_back)).stream()]
    if real_only:
        history = [c for c in history if not is_sample(c)]
    records = [c for c in history if int(c.get("started_at") or 0) >= since]
    cfg = await store.config_snapshot()
    human = float(cfg["limits"].get("human_cost_per_resolved_inr") or HUMAN_COST_PER_RESOLVED_INR)
    approvals: int | None
    try:  # approval cards raised in live calls, from the audit log (the permission layer's record)
        approvals = sum(1 async for d in store.db().collection("audit").where(filter=FieldFilter("ts", ">=", since)).stream()
                        if (d.to_dict() or {}).get("decision") == "queued")
    except Exception:
        approvals = None  # fall back to the per-call counts
    out = build(records, approvals, range_, history=history, human_cost_inr=human)
    out["real_only"] = real_only
    return out
