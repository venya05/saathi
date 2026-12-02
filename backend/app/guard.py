"""Public-URL guards for the deployed demo: a shared demo access code and a daily cap on voice calls.

- Access code (env DEMO_ACCESS_CODE; empty = off, the local dev default). Required on everything that spends Gemini
  money or can reach a caller: /ws/call, /ws/sop, /ws/console, /ws/listen, Test Call Lab POST/DELETE, SOP draft test runs,
  Insights POSTs.
    REST:       header  X-Demo-Code: <code>
    WebSocket:  query   ?code=<code>         (browsers can't set headers on a WebSocket)
  Wrong/missing -> REST 401 {"error": "...", "code": "access_code"}; WebSocket: {"type": "error", "code":
  "access_code", ...} then close 4401.
- Voice calls per day (env VOICE_CALLS_PER_DAY, default 40; IST day; Firestore `usage/voice-YYYY-MM-DD`). A customer
  call counts when it starts (a pre-warmed socket that never starts doesn't); a Test Call Lab voice run counts one
  per persona. Over the cap -> REST 429 {"code": "daily_limit"}; WebSocket {"type": "error", "code": "daily_limit"}
  then close 4429.
"""
from __future__ import annotations

import hmac
import logging
import time

from fastapi import Header, HTTPException, WebSocket
from google.cloud import firestore

from . import config, store

log = logging.getLogger("saathi.guard")

CODE_MSG = "This demo needs an access code. Enter the code you were given."
LIMIT_MSG = "Today's demo voice calls are used up ({n} per day). Please try again tomorrow."


def code_ok(code: str | None) -> bool:
    want = config.DEMO_ACCESS_CODE
    return not want or hmac.compare_digest((code or "").strip().encode(), want.encode())


async def require_code(x_demo_code: str | None = Header(None)) -> None:
    """FastAPI dependency for REST routes."""
    if not code_ok(x_demo_code):
        raise HTTPException(401, CODE_MSG)


async def ws_code_ok(ws: WebSocket) -> bool:
    """Call after ws.accept(). Sends the error and closes the socket when the code is wrong."""
    if code_ok(ws.query_params.get("code")):
        return True
    await ws_reject(ws, "access_code", CODE_MSG, 4401)
    return False


async def ws_reject(ws: WebSocket, code: str, message: str, close_code: int) -> None:
    try:
        await ws.send_json({"type": "error", "code": code, "message": message})
        await ws.close(code=close_code, reason=code)
    except Exception:
        pass


def _doc_id() -> str:
    return "voice-" + time.strftime("%Y-%m-%d", time.gmtime(time.time() + 5.5 * 3600))  # IST day


async def voice_calls_today() -> int:
    doc = await store.get_doc("usage", _doc_id())
    return int((doc or {}).get("count", 0))


async def voice_left() -> int:
    return config.VOICE_CALLS_PER_DAY - await voice_calls_today()


async def count_voice(n: int = 1, what: str = "call") -> None:
    try:
        await store.db().collection("usage").document(_doc_id()).set(
            {"count": firestore.Increment(n), "updated_at": int(time.time() * 1000)}, merge=True)
    except Exception as e:  # never break a call over the counter
        log.warning("could not count voice %s: %s", what, e)


def limit_message() -> str:
    return LIMIT_MSG.format(n=config.VOICE_CALLS_PER_DAY)
