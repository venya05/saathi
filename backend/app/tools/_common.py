"""Shared helpers for tool modules."""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from .. import store

STATUS_WORDS = {"placed": "placed, not packed yet", "packed": "packed, waiting for pickup",
                "shipped": "shipped, in transit", "delivered": "delivered"}


def today() -> date:
    from ..clock import today as _today  # IST, pinnable with SAATHI_TODAY
    return _today()


def day_words(iso: str | None) -> str:
    if not iso:
        return ""
    d = date.fromisoformat(iso)
    delta = (d - today()).days
    return {0: "today", 1: "tomorrow", 2: "day after tomorrow"}.get(delta, d.strftime("%-d %B"))


def add_months(iso: str, months: int) -> str:
    d = date.fromisoformat(iso)
    m = d.month - 1 + months
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, 28)).isoformat()


def digits(s: str) -> str:
    return re.sub(r"\D", "", s or "")


async def caller_order(call: Any, order_id: str) -> dict[str, Any] | None:
    o = await store.get_doc("orders", digits(order_id) or order_id)
    return o if o and o["customer_id"] == call.customer_id else None


async def caller_subscription(call: Any, subscription_id: str) -> dict[str, Any] | None:
    subs = await store.subscriptions_for(call.customer_id)
    if not subscription_id and len(subs) == 1:
        return subs[0]
    return next((s for s in subs if s["id"] == subscription_id), None)


def within_days(iso: str | None, days: int) -> bool:
    return bool(iso) and today() - date.fromisoformat(iso) <= timedelta(days=days)
