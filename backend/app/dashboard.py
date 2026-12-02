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


def build(records: list[dict[str, Any]], approvals: int | None, range_: str) -> dict[str, Any]:
    n = len(records)
    by_ai = [c for c in records if c.get("handled_by") in ("ai", "ai_approval") and c.get("outcome") == "resolved"]
    lat = [x for c in records for x in (c.get("latencies") or ([c["median_latency_ms"]] if c.get("median_latency_ms") else []))]
    outcomes = [o for c in records for o in c.get("outcomes") or []]
    saved = [o for o in outcomes if o["kind"] == "saved"]
    cancelled = [o for o in outcomes if o["kind"] == "cancelled"]
    revenue = sum(int(o.get("value_inr") or 0) for o in outcomes if o["kind"] in ("saved", "upsell"))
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
            "revenue_saved_inr": revenue,
            "cost_per_call_usd": round(sum(float(c.get("cost_usd") or 0) for c in records) / n, 3) if n else 0,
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
                    "date": c.get("date") or ist_date(int(c.get("started_at") or 0))} for c in recent],
    }


async def get(range_: str) -> dict[str, Any]:
    since = cutoff_ms(range_)
    col = store.db().collection("calls")
    records = [d.to_dict() async for d in col.where(filter=FieldFilter("started_at", ">=", since)).stream()]
    approvals: int | None
    try:  # approval cards raised in live calls, from the audit log (the permission layer's record)
        approvals = sum(1 async for d in store.db().collection("audit").where(filter=FieldFilter("ts", ">=", since)).stream()
                        if (d.to_dict() or {}).get("decision") == "queued")
    except Exception:
        approvals = None  # fall back to the per-call counts
    return build(records, approvals, range_)
