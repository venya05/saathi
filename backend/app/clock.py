"""'Today' for the business logic, in IST (Cloud Run runs in UTC; 00:00-05:30 IST would otherwise be yesterday).

SAATHI_TODAY=2026-12-13 pins the date (rehearsals, tests: "what does the demo look like on 13 Dec?").

Seeded orders and subscriptions carry date OFFSETS instead of dates (data/seed.json: eta_offset_days,
delivered_offset_days, next_charge_offset_days), resolved against today() whenever they are read, so every demo
scenario stays current without re-seeding. A real change (e.g. skip_subscription writing next_charge) stores an
absolute date, which then wins over the offset.
"""
from __future__ import annotations

import os
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

# absolute field <- offset field (days from today; negative = in the past)
OFFSET_FIELDS = {
    "orders": {"eta": "eta_offset_days", "delivered_on": "delivered_offset_days"},
    "subscriptions": {"next_charge": "next_charge_offset_days"},
}


def today() -> date:
    pinned = os.getenv("SAATHI_TODAY", "").strip()
    return date.fromisoformat(pinned) if pinned else datetime.now(IST).date()


def resolve(coll: str, doc: dict[str, Any] | None) -> dict[str, Any] | None:
    """Fill absolute dates from offsets (a copy; the stored doc keeps its offsets)."""
    fields = OFFSET_FIELDS.get(coll)
    if not doc or not fields:
        return doc
    out = dict(doc)
    t = today()
    for absolute, offset in fields.items():
        if not out.get(absolute) and isinstance(out.get(offset), int):
            out[absolute] = (t + timedelta(days=out[offset])).isoformat()
    return out
