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
    _publish(config.PUBSUB_TOPIC, record)
