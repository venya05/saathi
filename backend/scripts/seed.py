"""Load data/seed.json into Firestore.

Usage (from backend/):
    .venv/bin/python -m scripts.seed            # upsert seed docs
    .venv/bin/python -m scripts.seed --reset    # wipe seed + runtime collections first (clean rehearsal)

Layout (doc id = natural id):
    customers/{id}  products/{id}  orders/{id}  subscriptions/{id}  policies/{id}
    sops/{area}            the LIVE version only (what get_sop reads)
    sop_versions/{area}@v{n}  every version: live / draft / retired (FR8)
    glossary/{slug}  settings/{key}  integrations/{connector}
    calls/{id}  (30 synthetic past calls, source="seed")
    config/limits
Runtime collections cleared by --reset: approvals, audit, otps, live_calls, followups, tickets, sop_audit.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from google.cloud import firestore

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from app import config  # noqa: E402

SEED = ROOT / "data" / "seed.json"
SEED_TS = 1796083200000  # 1 Dec 2026, shown as the date of seeded SOP versions

# seed key -> (collection, id field)
LISTS = {
    "customers": ("customers", "id"),
    "products": ("products", "id"),
    "orders": ("orders", "id"),
    "subscriptions": ("subscriptions", "id"),
    "policies": ("policies", "id"),
    "sops": ("sops", "area"),
    "glossary": ("glossary", "term"),
    "settings": ("settings", "key"),
    "integrations": ("integrations", "connector"),
    "calls": ("calls", "id"),
}
RUNTIME = ["approvals", "audit", "otps", "live_calls", "followups", "tickets", "sop_audit"]


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def wipe(db: firestore.Client, name: str) -> int:
    n = 0
    while True:
        docs = list(db.collection(name).limit(400).stream())
        if not docs:
            return n
        batch = db.batch()
        for d in docs:
            for sub in d.reference.collections():  # e.g. live_calls/{id}/turns
                for sd in sub.stream():
                    sd.reference.delete()
            batch.delete(d.reference)
        batch.commit()
        n += len(docs)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true", help="delete seed + runtime collections first")
    args = ap.parse_args()

    data = json.loads(SEED.read_text())
    db = firestore.Client(project=config.PROJECT)
    print(f"Firestore project={config.PROJECT}")

    if args.reset:
        for name in [c for c, _ in LISTS.values()] + ["sop_versions"] + RUNTIME + ["config"]:
            n = wipe(db, name)
            if n:
                print(f"  wiped {name}: {n}")

    counts: dict[str, int] = {}
    batch, pending = db.batch(), 0
    for key, (coll, idf) in LISTS.items():
        for item in data.get(key, []):
            doc_id = slug(item[idf]) if coll == "glossary" else str(item[idf])
            doc = dict(item)
            if coll == "calls":
                doc.setdefault("source", "seed")
            writes = []
            if coll == "sops":
                doc.setdefault("version", 1)
                doc.setdefault("status", "live")
                doc.setdefault("created_at", SEED_TS)
                writes.append(("sop_versions", f"{doc_id}@v{doc['version']}", {**doc, "id": f"{doc_id}@v{doc['version']}"}))
                if doc["status"] == "live":  # drafts never reach the live collection
                    writes.append(("sops", doc_id, doc))
            else:
                writes.append((coll, doc_id, doc))
            for wc, wid, wdoc in writes:
                batch.set(db.collection(wc).document(wid), wdoc)
                pending += 1
                counts[wc] = counts.get(wc, 0) + 1
            if pending >= 400:
                batch.commit()
                batch, pending = db.batch(), 0
    batch.set(db.collection("config").document("limits"), data["limits"])
    batch.commit()
    counts["config"] = 1

    # verify by reading back
    print("Seeded (written / read back):")
    for coll, n in counts.items():
        got = db.collection(coll).count().get()[0][0].value
        flag = "" if got == n else "  <-- MISMATCH"
        print(f"  {coll:14} {n:3} / {got:3}{flag}")
    ramesh = list(db.collection("customers").where(filter=firestore.FieldFilter("phone", "==", "+919800000210")).limit(1).stream())
    print("Phone lookup +919800000210 ->", ramesh[0].to_dict()["name"] if ramesh else "NOT FOUND")


if __name__ == "__main__":
    main()
