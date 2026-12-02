"""Registry of live calls, so tools (which only get an ADK ToolContext) can reach their call.
ADK session id == call_id."""
from __future__ import annotations

from typing import Any

active: dict[str, Any] = {}  # call_id -> LiveCall


def get(call_id: str) -> Any:
    return active.get(call_id)
