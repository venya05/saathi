"""In-process fan-out of console events (docs/API.md section 2) to every /ws/console socket.
Single Cloud Run instance per demo is enough; swap for Firestore listeners if we scale out."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

log = logging.getLogger("saathi.hub")
HISTORY_PER_CALL = 400
RECENT_ENDED = 5


class Hub:
    def __init__(self) -> None:
        self._subs: set[asyncio.Queue] = set()
        self.who: dict[asyncio.Queue, dict[str, str]] = {}  # console socket -> {"role", "name"} (from "hello")
        self.calls: dict[str, dict[str, Any]] = {}       # call_id -> CallSummary
        self.approvals: dict[str, dict[str, Any]] = {}   # approval_id -> Approval
        # Replayed to a console that connects mid-call or after the call ended.
        self.history: dict[str, list[dict[str, Any]]] = {}  # call_id -> events
        self.ended: dict[str, dict[str, Any]] = {}          # call_id -> last CallSummary (+ ended info)

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)
        self.who.pop(q, None)

    def identify(self, q: asyncio.Queue, role: str, name: str) -> None:
        self.who[q] = {"role": role, "name": name}

    def send_to(self, name: str, event: dict[str, Any]) -> int:
        """Deliver to the console(s) of one person only (private: not broadcast, not replayed). -> sockets reached."""
        n = 0
        for q, w in list(self.who.items()):
            if w["name"].casefold() == name.casefold() and q in self._subs:
                try:
                    q.put_nowait(event)
                    n += 1
                except asyncio.QueueFull:
                    log.warning("console of %s too slow; dropping private %s", name, event.get("type"))
        return n

    def snapshot(self) -> dict[str, Any]:
        return {"type": "snapshot", "calls": list(self.calls.values()),
                "recent": list(self.ended.values())[::-1],
                "approvals": [a for a in self.approvals.values() if a["status"] == "pending"]}

    def replay(self) -> list[dict[str, Any]]:
        live = [cid for cid in self.history if cid in self.calls or cid in self.ended]
        return [e for cid in live for e in self.history[cid]]

    def _remember(self, event: dict[str, Any]) -> None:
        cid = event.get("call_id") or (event.get("entry") or {}).get("call_id")
        if not cid or event.get("type") in ("call_started", "call_updated", "approval_requested", "approval_resolved"):
            return
        h = self.history.setdefault(cid, [])
        h.append(event)
        del h[:-HISTORY_PER_CALL]
        if event.get("type") == "call_ended":
            summary = self.calls.get(cid) or self.ended.get(cid)
            if summary:
                self.ended[cid] = {**summary, "ended": True, "duration_s": event.get("duration_s"),
                                   "cost_usd": event.get("cost_usd"), "outcome": event.get("outcome")}
            while len(self.ended) > RECENT_ENDED:
                old = next(iter(self.ended))
                self.ended.pop(old)
                self.history.pop(old, None)

    def clear_ended(self) -> dict[str, int]:
        """Demo reset: forget everything about calls that are not live ("Just ended", replay history, approvals),
        then send every console a fresh snapshot (+ the live calls' replay) so its screen is cleaned at once."""
        live = set(self.calls)
        out = {"ended": len(self.ended),
               "history": sum(1 for c in self.history if c not in live),
               "approvals": sum(1 for a in self.approvals.values() if a.get("call_id") not in live)}
        self.ended.clear()
        self.history = {c: h for c, h in self.history.items() if c in live}
        self.approvals = {k: a for k, a in self.approvals.items() if a.get("call_id") in live}
        snap, replay = self.snapshot(), self.replay()
        for q in list(self._subs):
            for e in (snap, *replay):
                try:
                    q.put_nowait(e)
                except asyncio.QueueFull:
                    log.warning("console subscriber too slow; dropping reset snapshot")
                    break
        return out

    def publish(self, event: dict[str, Any]) -> None:
        self._remember(event)
        for q in list(self._subs):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                log.warning("console subscriber too slow; dropping event %s", event.get("type"))


hub = Hub()
