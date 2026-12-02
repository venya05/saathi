"""Pub/Sub publishing: audit entries now, one record per finished call on day 5.
Topics feed BigQuery through subscriptions created by infra/setup.sh (no BigQuery code here)."""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any

from google.cloud import pubsub_v1

from . import config

log = logging.getLogger("saathi.analytics")


@lru_cache
def _publisher() -> pubsub_v1.PublisherClient:
    return pubsub_v1.PublisherClient()


def _publish(topic: str, record: dict[str, Any]) -> None:
    try:
        fut = _publisher().publish(_publisher().topic_path(config.PROJECT, topic), json.dumps(record, default=str).encode())
        fut.add_done_callback(lambda f: f.exception() and log.warning("publish to %s failed: %s", topic, f.exception()))
    except Exception as e:  # analytics must never break a call
        log.warning("publish to %s failed: %s", topic, e)


def publish_audit(entry: dict[str, Any]) -> None:
    rec = dict(entry)
    rec["ts"] = datetime.fromtimestamp(entry["ts"] / 1000, tz=timezone.utc).isoformat()
    rec.pop("action_key", None)
    _publish(config.PUBSUB_AUDIT_TOPIC, rec)


def publish_call(record: dict[str, Any]) -> None:
    """One finished call -> Pub/Sub -> BigQuery saathi.calls (the subscription writes with the table schema)."""
    _publish(config.PUBSUB_TOPIC, call_row(record))


def call_row(r: dict[str, Any]) -> dict[str, Any]:
    """A call record (LiveCall.record / seed) in the BigQuery saathi.calls schema (infra/schemas/calls.json)."""
    outs = r.get("outcomes") or []
    ret = next((o for o in outs if o["kind"] in ("saved", "cancelled")), None)
    tools = []
    for t in r.get("tools") or []:
        tool, mode, status = (t.split(":") + ["", ""])[:3]
        tools.append({"tool": tool, "mode": mode, "status": status, "policy_id": None, "value_inr": None})
    return {
        "call_id": r["call_id"], "source": r.get("source") or ("seed" if r.get("synthetic") else "live"),
        "date": r.get("date"), "started_at": datetime.fromtimestamp(r["started_at"] / 1000, tz=timezone.utc).isoformat(),
        "customer_id": r.get("customer_id"), "language": r.get("lang"), "reason": r.get("reason_key"),
        "handled_by": {"ai_approval": "ai+approval", "copilot_ai": "human (copilot)", "copilot": "human (copilot)"}.get(
            r.get("handled_by", "ai"), r.get("handled_by", "ai")),
        "outcome": r.get("outcome"), "handoff_trigger": r.get("trigger"),
        "retention_action": ret["kind"] if ret else None, "retention_reason": ret.get("reason") if ret else None,
        "revenue_saved_inr": sum(int(o.get("value_inr") or 0) for o in outs if o["kind"] == "saved"),
        "upsell_inr": sum(int(o.get("value_inr") or 0) for o in outs if o["kind"] == "upsell"),
        "median_latency_ms": r.get("median_latency_ms"), "turns": r.get("turns"), "interruptions": r.get("interruptions"),
        "approvals": r.get("approvals"), "duration_s": r.get("duration_s"), "cost_usd": r.get("cost_usd"),
        "summary_en": r.get("summary_en"), "tool_calls": tools,
    }
