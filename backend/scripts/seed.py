"""Load data/seed.json into Firestore.

Usage (from backend/):
    .venv/bin/python -m scripts.seed            # upsert seed docs
    .venv/bin/python -m scripts.seed --reset    # wipe seed + runtime collections first (clean rehearsal)
    .venv/bin/python -m scripts.seed --only customers,orders,calls   # upsert just these lists

Layout (doc id = natural id):
    customers/{id}  products/{id}  orders/{id}  subscriptions/{id}  policies/{id}
    sops/{area}            the LIVE version only (what get_sop reads)
    sop_versions/{area}@v{n}  every version: live / draft / retired (FR8)
    glossary/{slug}  settings/{key}  integrations/{connector}
    calls/{id}  (30 synthetic past calls, source="seed")
    config/limits
Runtime collections cleared by --reset: approvals, audit, otps, live_calls, followups, tickets, sop_audit,
refunds (one idempotency doc per refunded order, refunds/refund-{order_id}).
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
RUNTIME = ["approvals", "audit", "otps", "live_calls", "followups", "tickets", "sop_audit", "refunds"]


CANCEL_REASONS = ["too_much_product", "too_expensive", "forgot_charge"]
REASON_TEXT = {"where_is_my_order": "Order status", "subscription": "Subscription", "return": "Return",
               "address_change": "Address change", "refund": "Refund", "new_order": "New order", "other": "Other"}


def _date_shift(data: dict) -> int:
    """Synthetic calls keep their spacing but move so the newest falls on today (IST): the dashboard's
    "today" / "last 7 days" and the Insights story stay current whenever the seed runs."""
    from datetime import date, datetime
    from zoneinfo import ZoneInfo
    dates = [c["date"] for c in data.get("calls", [])]
    if not dates:
        return 0
    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    return (today - date.fromisoformat(max(dates))).days


def synthetic_call(c: dict, data: dict, shift_days: int = 0) -> dict:
    """A seeded past call in the same shape as LiveCall.record() (what GET /api/dashboard reads)."""
    import time as _time
    from datetime import date, datetime, timedelta
    from zoneinfo import ZoneInfo
    n = int(re.sub(r"\D", "", c["id"]) or 0)
    d = date.fromisoformat(c["date"]) + timedelta(days=shift_days)
    day = datetime(d.year, d.month, d.day, 10, tzinfo=ZoneInfo("Asia/Kolkata"))
    started = int(day.timestamp() * 1000) + (n * 17 % 600) * 60_000  # spread through the day
    now_ms = int(_time.time() * 1000)
    if started > now_ms - 10 * 60_000:  # today's calls: never in the future
        started = now_ms - (n % 50 + 10) * 60_000
    cust = next((x for x in data["customers"] if x["id"] == c["customer_id"]), {})
    handled = {"ai+approval": "ai_approval"}.get(c["handled_by"], c["handled_by"])
    outcomes = []
    if c["outcome"] == "saved":
        outcomes.append({"kind": "saved", "reason": "too_much_product", "value_inr": c.get("revenue_saved_inr", 0), "detail": ""})
    elif c["outcome"] == "cancelled":
        outcomes.append({"kind": "cancelled", "reason": CANCEL_REASONS[n % 3], "value_inr": 0, "detail": ""})
    rec = {
        "call_id": c["id"], "customer_id": c["customer_id"], "name": cust.get("name", ""), "lang": c["language"],
        "reason": "Damaged item" if c.get("topic") else REASON_TEXT.get(c["reason"], "Call"), "reason_key": c["reason"],
        "started_at": started, "ended_at": started + c["duration_s"] * 1000, "duration_s": c["duration_s"],
        "date": datetime.fromtimestamp(started / 1000, ZoneInfo("Asia/Kolkata")).strftime("%Y-%m-%d"),
        "outcome": "handed_off" if handled == "copilot" else "resolved",
        "handled_by": handled, "handoff": handled.startswith("copilot"), "trigger": c.get("handoff_trigger"),
        "approvals": 1 if handled == "ai_approval" else 0, "median_latency_ms": c["median_latency_ms"],
        "latencies": [c["median_latency_ms"]], "cost_usd": c["cost_usd"], "outcomes": outcomes,
        "tools": [], "synthetic": True, "is_sample": True, "source": "seed",
    }
    if c.get("summary_en"):
        rec["summary_en"] = c["summary_en"]
    if c.get("topic"):
        rec["topic"] = c["topic"]
    return rec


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
    ap.add_argument("--only", default="", help="comma list of seed lists to upsert (e.g. customers,orders,calls); "
                                               "leaves everything else (settings, SOPs, glossary) as it is")
    args = ap.parse_args()
    only = {x.strip() for x in args.only.split(",") if x.strip()}
    if only and args.reset:
        raise SystemExit("--only and --reset don't mix")

    data = json.loads(SEED.read_text())
    db = firestore.Client(project=config.PROJECT)
    print(f"Firestore project={config.PROJECT}")

    if args.reset:
        for name in [c for c, _ in LISTS.values()] + ["sop_versions"] + RUNTIME + ["config"]:
            n = wipe(db, name)
            if n:
                print(f"  wiped {name}: {n}")

    shift = _date_shift(data)
    counts: dict[str, int] = {}
    batch, pending = db.batch(), 0
    for key, (coll, idf) in LISTS.items():
        if only and key not in only:
            continue
        for item in data.get(key, []):
            doc_id = slug(item[idf]) if coll == "glossary" else str(item[idf])
            doc = dict(item)
            if coll == "calls":
                doc = synthetic_call(doc, data, shift)
            writes = []
            if coll == "sops":
                doc.setdefault("version", 1)
                doc.setdefault("status", "live")
                doc.setdefault("created_at", SEED_TS)
                if doc["status"] == "live":
                    doc.setdefault("published_at", SEED_TS)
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
    if not only:
        batch.set(db.collection("config").document("limits"), data["limits"])
        counts["config"] = 1
    batch.commit()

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
