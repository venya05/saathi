"""Firestore access (collections mirror data/seed.json: customers, products, orders,
subscriptions, policies, sops, glossary, settings, integrations, calls, config/limits;
runtime: approvals, audit, otps, live_calls, followups, tickets)."""
from __future__ import annotations

import asyncio
from functools import lru_cache
from typing import Any

from google.cloud import firestore
from google.cloud.firestore_v1.base_query import FieldFilter

from . import clock, config


@lru_cache
def db() -> firestore.AsyncClient:
    return firestore.AsyncClient(project=config.PROJECT)


async def get_customer_by_phone(phone: str) -> dict[str, Any] | None:
    q = db().collection("customers").where(filter=FieldFilter("phone", "==", phone)).limit(1)
    async for d in q.stream():
        return d.to_dict()
    return None


async def _by_customer(coll: str, customer_id: str) -> list[dict[str, Any]]:
    key = f"{coll}:{customer_id}"
    hit = _cget(key, None)
    if hit is None:
        q = db().collection(coll).where(filter=FieldFilter("customer_id", "==", customer_id))
        hit = _cput(key, [d.to_dict() async for d in q.stream()])
    return [clock.resolve(coll, x) for x in hit]  # dates from offsets at READ time (the cache keeps offsets)


# Read cache: keeps Firestore round trips out of the voice turn. Static knowledge expires after
# STATIC_TTL_S; a caller's orders/subscriptions stay cached until any write to that collection.
STATIC_TTL_S = 60.0
_cache: dict[str, tuple[float, Any]] = {}


def _cget(key: str, ttl: float | None) -> Any:
    import time as _t
    hit = _cache.get(key)
    if hit and (ttl is None or _t.monotonic() - hit[0] < ttl):
        return hit[1]
    return None


def _cput(key: str, value: Any) -> Any:
    import time as _t
    _cache[key] = (_t.monotonic(), value)
    return value


def _cdrop(prefix: str) -> None:
    for k in [k for k in _cache if k.startswith(prefix)]:
        _cache.pop(k, None)


async def get_products() -> dict[str, dict[str, Any]]:
    hit = _cget("products", STATIC_TTL_S)
    if hit is not None:
        return hit
    return _cput("products", {d.id: d.to_dict() async for d in db().collection("products").stream()})


async def preload(phone: str) -> dict[str, Any] | None:
    """Everything Saathi should know before saying hello: customer, orders, subscriptions."""
    cust = await get_customer_by_phone(phone)
    if not cust:
        return None
    orders, subs, products = await asyncio.gather(
        _by_customer("orders", cust["id"]), _by_customer("subscriptions", cust["id"]), get_products()
    )
    orders.sort(key=lambda o: o["id"], reverse=True)
    return {"customer": cust, "orders": orders, "subscriptions": subs, "products": products}


async def demo_customers() -> list[dict[str, str]]:
    out = [d.to_dict() async for d in db().collection("customers").stream()]
    return [{"id": c["id"], "phone": c["phone"], "name": c["name"], "lang": c["preferred_language"]}
            for c in sorted(out, key=lambda c: c["id"])]


async def glossary() -> list[dict[str, Any]]:
    return [d.to_dict() async for d in db().collection("glossary").stream()]


async def glossary_terms() -> list[str]:
    return [g["term"] for g in await glossary()]


# ---------------------------------------------------------------- config (settings / limits / integrations)
# Cached for CONFIG_TTL_S; any write through this module invalidates it, so Settings changes apply on
# the very next tool call.
CONFIG_TTL_S = 2.0
_cfg: dict[str, Any] = {"at": 0.0}


async def config_snapshot() -> dict[str, Any]:
    import time as _t
    if _t.monotonic() - _cfg["at"] < CONFIG_TTL_S:
        return _cfg
    settings, integrations, limits = await asyncio.gather(
        _all("settings"), _all("integrations"), db().collection("config").document("limits").get()
    )
    _cfg.update(
        at=_t.monotonic(),
        settings={s["key"]: s for s in settings},
        integrations={i["connector"]: i for i in integrations},
        limits=limits.to_dict() or {},
    )
    return _cfg


def invalidate_config() -> None:
    _cfg["at"] = 0.0


async def _all(coll: str) -> list[dict[str, Any]]:
    return [d.to_dict() async for d in db().collection(coll).stream()]


async def set_mode(key: str, mode: str) -> dict[str, Any]:
    ref = db().collection("settings").document(key)
    await ref.update({"mode": mode})
    invalidate_config()
    return (await ref.get()).to_dict()


async def set_connected(connector: str, connected: bool) -> dict[str, Any]:
    ref = db().collection("integrations").document(connector)
    await ref.update({"connected": connected})
    invalidate_config()
    return (await ref.get()).to_dict()


async def update_limits(patch: dict[str, Any]) -> dict[str, Any]:
    ref = db().collection("config").document("limits")
    await ref.update(patch)
    invalidate_config()
    return (await ref.get()).to_dict()


# ---------------------------------------------------------------- entities
async def get_doc(coll: str, doc_id: str) -> dict[str, Any] | None:
    if coll == "sops":  # static knowledge
        hit = _cget(f"sops:{doc_id}", STATIC_TTL_S)
        if hit is not None:
            return hit or None
    snap = await db().collection(coll).document(doc_id).get()
    data = snap.to_dict() if snap.exists else None
    if coll == "sops":
        _cput(f"sops:{doc_id}", data or {})
    return clock.resolve(coll, data)


async def update_doc(coll: str, doc_id: str, patch: dict[str, Any]) -> None:
    await db().collection(coll).document(doc_id).update(patch)
    _cdrop(f"{coll}:")


async def set_doc(coll: str, doc_id: str, data: dict[str, Any]) -> None:
    await db().collection(coll).document(doc_id).set(data)
    _cdrop(f"{coll}:")


async def add_doc(coll: str, data: dict[str, Any]) -> str:
    _, ref = await db().collection(coll).add(data)
    return ref.id


async def orders_for(customer_id: str) -> list[dict[str, Any]]:
    out = await _by_customer("orders", customer_id)
    return sorted(out, key=lambda o: o["id"], reverse=True)


async def subscriptions_for(customer_id: str) -> list[dict[str, Any]]:
    return await _by_customer("subscriptions", customer_id)


async def live_sops() -> list[dict[str, Any]]:
    """Live SOPs only (the sops collection never holds drafts)."""
    hit = _cget("sops:*", STATIC_TTL_S)
    if hit is None:
        hit = _cput("sops:*", [x for x in await _all("sops") if x.get("status", "live") == "live"])
    return hit


async def all_policies() -> list[dict[str, Any]]:
    hit = _cget("policies", STATIC_TTL_S)
    return hit if hit is not None else _cput("policies", await _all("policies"))


async def next_order_id() -> str:
    ids = [int(d.id) async for d in db().collection("orders").stream() if d.id.isdigit()]
    return str(max(ids, default=4419) + 1)


# ---------------------------------------------------------------- refunds (idempotent, transactional)
def refund_key(order_id: str) -> str:
    """Idempotency key: at most one refund per order, whoever runs it (Auto, Approve, Copilot) and however often."""
    return f"refund-{order_id}"


async def refund_once(order_id: str, refund: dict[str, Any]) -> tuple[bool, dict[str, Any] | None]:
    """Write `refund` onto orders/{order_id} and refunds/{refund_key} in ONE Firestore transaction.

    Re-reads the order inside the transaction and aborts if it already has a refund or the idempotency doc
    exists (a second approval, a double tap, a retry after a timeout). Returns (True, None) when this call
    wrote the refund, (False, existing_refund) when it aborted."""
    from google.cloud.firestore import async_transactional

    order_ref = db().collection("orders").document(order_id)
    key_ref = db().collection("refunds").document(refund_key(order_id))

    @async_transactional
    async def txn(transaction: Any) -> tuple[bool, dict[str, Any] | None]:
        order_snap = await order_ref.get(transaction=transaction)
        key_snap = await key_ref.get(transaction=transaction)
        if not order_snap.exists:
            return False, {"status": "order_missing"}
        existing = (order_snap.to_dict() or {}).get("refund")
        if existing or key_snap.exists:
            return False, existing or key_snap.to_dict()
        transaction.update(order_ref, {"refund": refund})
        transaction.create(key_ref, {**refund, "order_id": order_id, "idempotency_key": refund_key(order_id)})
        return True, None

    from google.api_core.exceptions import Aborted

    try:
        out = await txn(db().transaction(max_attempts=10))
    except Aborted:  # contention outlasted the retries: some other writer won. Report it if it did, else re-raise.
        snap = await key_ref.get()
        if not snap.exists:
            raise
        out = (False, snap.to_dict())
    _cdrop("orders:")
    return out
