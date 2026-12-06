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


# ---------------------------------------------------------------- memory strip (<= 3 third-person items)
import json  # noqa: E402
from types import SimpleNamespace  # noqa: E402

PRE = {"customer": {"id": "c01", "name": "Ramesh Kumar", "preferred_language": "hinglish"},
       "orders": [{"id": "4417", "status": "placed", "address": "Koramangala, Bengaluru"},
                  {"id": "4410", "status": "delivered", "address": "Koramangala, Bengaluru"}],
       "subscriptions": [{"id": "s02", "status": "active", "next_charge": "2026-12-19"}]}


def _flash_returns(monkeypatch, items):
    async def gen(model, prompt, cfg):
        gen.prompt = prompt
        return SimpleNamespace(text=json.dumps({"items": items}), usage_metadata=None)
    monkeypatch.setattr(memory.flash, "generate", gen)
    return gen


async def test_strip_drops_first_person_and_contradictions(monkeypatch):
    gen = _flash_returns(monkeypatch, [
        "Paused subscription on 6 Dec",
        "I want my order delivered fast",          # first person (raw Memory Bank text)
        "Order #4417 delivered",                    # record says placed
        "Cancelled subscription on 1 Dec",          # record says active
        "Order #9999 refunded",                     # not this caller's order
        "Moved to Indiranagar",
        "Prefers Hinglish", "Asked about whey protein flavours"])
    items = await memory.strip_items(["(6 Dec) I paused my subscription for one month", "I prefer Hinglish"], PRE)
    assert items == ["Paused subscription on 6 Dec", "Moved to Indiranagar", "Prefers Hinglish"]
    assert "Order #4417: placed" in gen.prompt  # the model sees the current record


async def test_strip_pads_with_record_and_caps_at_three(monkeypatch):
    _flash_returns(monkeypatch, ["Paused subscription on 6 Dec"])
    assert await memory.strip_items(["(6 Dec) I paused my subscription"], PRE) == [
        "Paused subscription on 6 Dec", "Prefers Hinglish", "Order #4417 placed"]


async def test_strip_without_memories_or_when_flash_fails(monkeypatch):
    assert await memory.strip_items([], PRE) == ["Prefers Hinglish", "Order #4417 placed", "1 active subscription"]

    async def boom(*a):
        raise RuntimeError("quota")
    monkeypatch.setattr(memory.flash, "generate", boom)
    items = await memory.strip_items(["I prefer English and my order is late"], PRE)
    assert items == memory.record_items(PRE)  # never the raw first-person memory text


def test_clean_items_strips_dates_and_long_text():
    assert memory.clean_items(["(6 Dec) Moved to Indiranagar.", "x" * 80, "moved to indiranagar"], PRE) == ["Moved to Indiranagar"]
