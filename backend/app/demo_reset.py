"""Demo reset (POST /api/demo/reset; Cloud Scheduler calls it daily at 03:00 IST, 6–20 Dec).

Puts the demo back to the seed state so every rehearsal / judge visit starts the same:
  - demo customers (every customer in data/seed.json): customer docs, orders, subscriptions re-written from the
    seed; orders/subscriptions they gained at runtime (COD orders etc.) deleted
  - runtime collections cleared: otps, refunds (idempotency docs), approvals, tickets, followups
  - console hub (this instance's memory): ended calls ("Just ended"), their replay history and approvals; every
    open console gets a fresh snapshot
  - SOPs: every area back to its seed version as live; drafts / later versions removed (sop_versions + sops)
  - caller memory: Memory Bank memories (scope user_id = customer id) and local `memories/{id}` deleted; counted
    before and after so the response proves they are gone
Leaves alone: Settings modes + limits, integrations, the call log (dashboard), audit, Test Call Lab, sop_audit.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path
from typing import Any

from google.cloud.firestore_v1.base_query import FieldFilter

from . import config, store
from .hub import hub

log = logging.getLogger("saathi.reset")

_HERE = Path(__file__).resolve()
# repo: <root>/backend/app/demo_reset.py -> <root>/data; container: /srv/app -> /srv/data
SEED_PATHS = [_HERE.parents[2] / "data" / "seed.json", _HERE.parents[1] / "data" / "seed.json"]
SEED_TS = 1796083200000  # same as scripts/seed.py
RUNTIME = ["otps", "refunds", "approvals", "tickets", "followups"]
_lock = asyncio.Lock()


def load_seed() -> dict[str, Any]:
    for p in SEED_PATHS:
        if p.is_file():
            return json.loads(p.read_text())
    raise FileNotFoundError("data/seed.json not found")


async def _wipe(coll: str) -> int:
    n = 0
    while True:
        docs = [d async for d in store.db().collection(coll).limit(400).stream()]
        if not docs:
            return n
        batch = store.db().batch()
        for d in docs:
            batch.delete(d.reference)
        await batch.commit()
        n += len(docs)


async def _reseed_owned(coll: str, items: list[dict[str, Any]], customer_ids: set[str]) -> dict[str, int]:
    keep = {str(i["id"]) for i in items}
    removed = 0
    for cid in customer_ids:
        q = store.db().collection(coll).where(filter=FieldFilter("customer_id", "==", cid))
        async for d in q.stream():
            if d.id not in keep:
                await d.reference.delete()
                removed += 1
    batch = store.db().batch()
    for i in items:
        batch.set(store.db().collection(coll).document(str(i["id"])), i)
    await batch.commit()
    return {"written": len(items), "removed": removed}


async def _reset_sops(seed_sops: list[dict[str, Any]]) -> dict[str, Any]:
    removed = 0
    areas: list[str] = []
    seed_ids = set()
    batch = store.db().batch()
    for s in seed_sops:
        area = s["area"]
        doc = dict(s)
        doc.setdefault("version", 1)
        doc.setdefault("status", "live")
        doc.setdefault("created_at", SEED_TS)
        if doc["status"] == "live":
            doc.setdefault("published_at", SEED_TS)
            areas.append(area)
            batch.set(store.db().collection("sops").document(area), doc)
        vid = f"{area}@v{doc['version']}"
        seed_ids.add(vid)
        batch.set(store.db().collection("sop_versions").document(vid), {**doc, "id": vid})
    await batch.commit()
    async for d in store.db().collection("sop_versions").stream():
        if d.id not in seed_ids:
            await d.reference.delete()
            removed += 1
    live = set(areas)
    async for d in store.db().collection("sops").stream():  # areas created after the seed
        if d.id not in live:
            await d.reference.delete()
            removed += 1
    return {"live": sorted(areas), "removed_versions": removed}


def _bank():
    import vertexai
    client = vertexai.Client(project=config.PROJECT, location=config.AGENT_ENGINE_LOCATION)
    name = (f"projects/{config.PROJECT}/locations/{config.AGENT_ENGINE_LOCATION}"
            f"/reasoningEngines/{config.AGENT_ENGINE_ID}")
    return client, name


def _bank_list(customer_ids: set[str]) -> list[Any]:
    client, name = _bank()
    return [m for m in client.agent_engines.memories.list(name=name)
            if (m.scope or {}).get("user_id") in customer_ids]


async def _count_bank_memories(customer_ids: set[str]) -> int | None:
    if not config.AGENT_ENGINE_ID:
        return None
    return len(await asyncio.to_thread(_bank_list, customer_ids))


async def _delete_bank_memories(customer_ids: set[str]) -> int | str:
    if not config.AGENT_ENGINE_ID:
        return "off"

    def run() -> int:
        client, _ = _bank()
        found = _bank_list(customer_ids)  # list first: deleting while paging can skip items
        for m in found:
            client.agent_engines.memories.delete(name=m.name)
        return len(found)

    return await asyncio.to_thread(run)


async def _count_local(customer_ids: set[str]) -> int:
    return sum([1 for cid in customer_ids if (await store.db().collection("memories").document(cid).get()).exists])


async def _memory_counts(customer_ids: set[str]) -> dict[str, Any]:
    bank: Any = None
    for attempt in (1, 2):  # the first Memory Bank call on a fresh instance failed once (6 Dec); retry once
        try:
            bank = await _count_bank_memories(customer_ids)
            break
        except Exception as e:
            log.warning("Memory Bank count failed (attempt %d): %s", attempt, repr(e)[:300])
            bank = f"error: {type(e).__name__}"
            if attempt == 1:
                await asyncio.sleep(1)
    return {"memory_bank": "off" if bank is None else bank, "local": await _count_local(customer_ids)}


async def reset(by: str = "manager") -> dict[str, Any]:
    async with _lock:
        t = time.monotonic()
        seed = load_seed()
        cids = {c["id"] for c in seed["customers"]}
        out: dict[str, Any] = {}

        batch = store.db().batch()
        for c in seed["customers"]:
            batch.set(store.db().collection("customers").document(str(c["id"])), c)
        await batch.commit()
        out["customers"] = len(seed["customers"])
        out["orders"] = await _reseed_owned("orders", seed.get("orders", []), cids)
        out["subscriptions"] = await _reseed_owned("subscriptions", seed.get("subscriptions", []), cids)
        out["cleared"] = {c: await _wipe(c) for c in RUNTIME}
        out["sops"] = await _reset_sops(seed.get("sops", []))

        before = await _memory_counts(cids)
        local = 0
        for cid in cids:
            ref = store.db().collection("memories").document(cid)
            if (await ref.get()).exists:
                await ref.delete()
                local += 1
        try:
            bank = await _delete_bank_memories(cids)
        except Exception as e:  # report, don't fail the whole reset
            log.warning("Memory Bank delete failed: %s", repr(e)[:200])
            bank = f"error: {type(e).__name__}"
        after = await _memory_counts(cids)
        if after["memory_bank"] not in (0, "off"):  # deletes are long-running operations; give them a moment
            await asyncio.sleep(3)
            after = await _memory_counts(cids)
        out["memories"] = {"memory_bank": bank, "local": local, "before": before, "after": after}
        out["hub"] = hub.clear_ended()

        store._cache.clear()
        store.invalidate_config()
        out["took_ms"] = int((time.monotonic() - t) * 1000)
        out["reset_at"] = int(time.time() * 1000)
        log.info("DEMO RESET by %s: %s", by, out)
        return out
