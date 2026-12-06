"""Call history (docs/API.md): every finished call from Firestore, newest first, searchable, with full detail.

  GET /api/calls?limit=&cursor=&q=   -> {calls: [CallListItem], next_cursor}
  GET /api/calls/{id}                -> CallDetail (record + transcript with English lines, tool calls, events)

Sources: `calls/{id}` (one row per finished call: LiveCall.record(), also the dashboard's source) and
`call_details/{id}` (LiveCall.details(): transcript, tool calls, Copilot/whisper events; written at call end).
Seeded synthetic calls have no details: their transcript is empty and `details_available` is false.
The collection is small (demo scale), so it is read whole and sorted/filtered here; Firestore has no text search.
"""
from __future__ import annotations

from typing import Any

from . import calls, store

LIMIT_DEFAULT, LIMIT_MAX = 20, 100
LIST_FIELDS = ("call_id", "customer_id", "name", "phone_masked", "lang", "reason", "reason_key", "started_at",
               "ended_at", "duration_s", "outcome", "handled_by", "handoff", "trigger", "approvals", "cost_usd",
               "median_latency_ms", "summary_en", "is_sample", "synthetic", "dry_run")
SEARCH_FIELDS = ("name", "customer_id", "reason", "reason_key", "summary_en", "call_id", "phone_masked", "lang",
                 "outcome", "handled_by")


class CursorError(ValueError):
    pass


def _key(r: dict[str, Any]) -> tuple[int, str]:
    return int(r.get("started_at") or 0), str(r.get("call_id") or "")


def _cursor(r: dict[str, Any]) -> str:
    started, cid = _key(r)
    return f"{started}:{cid}"


def _parse_cursor(c: str) -> tuple[int, str]:
    try:
        started, cid = c.split(":", 1)
        return int(started), cid
    except ValueError:
        raise CursorError("bad cursor; pass next_cursor from the previous page")


def _matches(r: dict[str, Any], words: list[str]) -> bool:
    hay = " ".join(str(r.get(f) or "") for f in SEARCH_FIELDS).replace("_", " ").casefold()
    return all(w in hay for w in words)


def list_item(r: dict[str, Any]) -> dict[str, Any]:
    item = {k: r.get(k) for k in LIST_FIELDS}
    item["call_id"] = item["call_id"] or r.get("_id")
    item["has_recording"] = bool(r.get("recording"))
    return item


async def _records() -> list[dict[str, Any]]:
    out = []
    async for d in store.db().collection("calls").stream():
        r = d.to_dict() or {}
        r.setdefault("call_id", d.id)
        out.append(r)
    return out


async def list_calls(limit: int = LIMIT_DEFAULT, cursor: str = "", q: str = "") -> dict[str, Any]:
    limit = max(1, min(int(limit or LIMIT_DEFAULT), LIMIT_MAX))
    rows = sorted(await _records(), key=_key, reverse=True)
    words = [w for w in q.casefold().replace("_", " ").split() if w]
    if words:
        rows = [r for r in rows if _matches(r, words)]
    if cursor:
        after = _parse_cursor(cursor)
        rows = [r for r in rows if _key(r) < after]
    page = rows[:limit]
    return {"calls": [list_item(r) for r in page],
            "next_cursor": _cursor(page[-1]) if len(rows) > limit else None}


async def get_call(call_id: str) -> dict[str, Any] | None:
    live = calls.get(call_id)
    if live is not None and not getattr(live, "testlab", False) and getattr(live, "t_start", None) is not None:
        rec = live.record(live._elapsed(), live.cost(live._elapsed())["total_usd"], "live")
        return {**rec, **live.details(), "status": "live", "details_available": True,
                "recording": {"available": False}}
    rec = await store.get_doc("calls", call_id)
    if not rec:
        return None
    det = await store.get_doc("call_details", call_id)
    rec_info = rec.get("recording") or None
    return {
        **rec, "call_id": rec.get("call_id") or call_id, "status": "ended",
        "transcript": (det or {}).get("transcript", []), "tool_calls": (det or {}).get("tool_calls", []),
        "events": (det or {}).get("events", []), "followups": (det or {}).get("followups", []),
        "details_available": det is not None,
        "recording": {"available": bool(rec_info), **({"duration_s": rec_info.get("duration_s"),
                                                       "format": rec_info.get("format")} if rec_info else {})},
    }
