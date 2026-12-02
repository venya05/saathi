"""Firestore access (collections mirror data/seed.json: customers, products, orders,
subscriptions, policies, sops, glossary, settings, limits, integrations, calls, approvals, audit)."""
from functools import lru_cache

from google.cloud import firestore

from . import config


@lru_cache
def db() -> firestore.AsyncClient:
    return firestore.AsyncClient(project=config.PROJECT)
