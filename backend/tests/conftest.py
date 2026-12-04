"""Shared fakes: tests never touch Gemini, and only tests marked `firestore` touch Firestore."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import calls  # noqa: E402

CFG = {
    "settings": {
        "refund_small": {"key": "refund_small", "tool": "refund_order", "mode": "auto", "label": "Refund up to the limit"},
        "refund_large": {"key": "refund_large", "tool": "refund_order", "mode": "approval", "label": "Refund above the limit"},
        "damaged_item": {"key": "damaged_item", "tool": "refund_order", "mode": "copilot", "label": "Damaged-item complaint"},
    },
    "integrations": {},
    "limits": {"refund_auto_max_inr": 1500, "otp_required_for": ["refund_order"]},
}


class FakeCall:
    def __init__(self, customer_id: str = "c02", dry_run: bool = False):
        self.call_id = self.session_id = "test-call"
        self.customer_id = customer_id
        self.dry_run = dry_run
        self.testlab = True
        self.otp_verified = True
        self.ai_muted = False
        self.actions_done = 0
        self.tools: list[dict[str, Any]] = []
        self.pre = {"customer": {"name": "Priya Iyer", "channel": "WhatsApp"}}

    def emit_tool(self, tc: dict[str, Any]) -> None:
        self.tools.append(tc)


@pytest.fixture
def call():
    c = FakeCall()
    calls.active[c.call_id] = c
    yield c
    calls.active.pop(c.call_id, None)


@pytest.fixture
def ctx(call):
    return SimpleNamespace(session=SimpleNamespace(id=call.call_id))
