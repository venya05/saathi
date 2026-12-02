"""Firestore access (collections mirror data/seed.json: customers, products, orders,
subscriptions, policies, sops, glossary, settings, integrations, calls, config/limits;
runtime: approvals, audit, otps, live_calls, followups, tickets)."""
from __future__ import annotations

import asyncio
from functools import lru_cache
from typing import Any

from google.cloud import firestore
from google.cloud.firestore_v1.base_query import FieldFilter

from . import config


@lru_cache
def db() -> firestore.AsyncClient:
    return firestore.AsyncClient(project=config.PROJECT)


async def get_customer_by_phone(phone: str) -> dict[str, Any] | None:
    q = db().collection("customers").where(filter=FieldFilter("phone", "==", phone)).limit(1)
    async for d in q.stream():
        return d.to_dict()
    return None


async def _by_customer(coll: str, customer_id: str) -> list[dict[str, Any]]:
    q = db().collection(coll).where(filter=FieldFilter("customer_id", "==", customer_id))
    return [d.to_dict() async for d in q.stream()]


async def get_products() -> dict[str, dict[str, Any]]:
    return {d.id: d.to_dict() async for d in db().collection("products").stream()}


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
    return [{"phone": c["phone"], "name": c["name"], "lang": c["preferred_language"]} for c in sorted(out, key=lambda c: c["id"])]


async def glossary_terms() -> list[str]:
    return [d.to_dict()["term"] async for d in db().collection("glossary").stream()]
