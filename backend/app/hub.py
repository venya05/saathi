"""In-process fan-out of console events (docs/API.md section 2) to every /ws/console socket.
Single Cloud Run instance per demo is enough; swap for Firestore listeners if we scale out."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

log = logging.getLogger("saathi.hub")


class Hub:
    def __init__(self) -> None:
        self._subs: set[asyncio.Queue] = set()
        self.calls: dict[str, dict[str, Any]] = {}       # call_id -> CallSummary
        self.approvals: dict[str, dict[str, Any]] = {}   # approval_id -> Approval

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)

    def snapshot(self) -> dict[str, Any]:
        return {"type": "snapshot", "calls": list(self.calls.values()),
                "approvals": [a for a in self.approvals.values() if a["status"] == "pending"]}

    def publish(self, event: dict[str, Any]) -> None:
        for q in list(self._subs):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                log.warning("console subscriber too slow; dropping event %s", event.get("type"))


hub = Hub()
