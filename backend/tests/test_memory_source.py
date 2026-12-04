"""The console's memory strip gets a stable `source_code`: memory_bank | local (| customer_record)."""
from __future__ import annotations

import pytest

from app import memory


async def _ok(cid):
    return ["Prefers Hinglish"]


async def _boom(cid):
    raise RuntimeError("unreachable")


@pytest.mark.parametrize("backend,bank,local,expect", [
    ("memory_bank", _ok, _ok, "memory_bank"),
    ("memory_bank", _boom, _ok, "local"),          # Memory Bank down: local fallback
    ("local", _boom, _ok, "local"),
    ("memory_bank", _boom, _boom, "customer_record"),
])
async def test_recall_returns_stable_code(monkeypatch, backend, bank, local, expect):
    monkeypatch.setattr(memory, "backend", lambda: backend)
    monkeypatch.setattr(memory, "_bank_recall", bank)
    monkeypatch.setattr(memory, "_local_recall", local)
    _, code = await memory.recall("c01")
    assert code == expect and code in memory.SOURCE_LABELS
