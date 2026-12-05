"""In-memory stand-in for the parts of firestore.AsyncClient that store.py reads, loaded from data/seed.json
exactly as scripts/seed.py writes it (doc id = natural id)."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

SEED = Path(__file__).resolve().parents[2] / "data" / "seed.json"


class Snap:
    def __init__(self, doc_id: str, data: dict[str, Any] | None, coll: dict[str, Any] | None = None):
        self.id, self._data, self.exists = doc_id, data, data is not None
        self.reference = Doc(coll if coll is not None else {}, doc_id)

    def to_dict(self) -> dict[str, Any] | None:
        return copy.deepcopy(self._data)


class Doc:
    def __init__(self, coll: dict[str, Any], doc_id: str):
        self.coll, self.id = coll, doc_id

    async def get(self, transaction: Any = None) -> Snap:
        return Snap(self.id, self.coll.get(self.id), self.coll)

    async def delete(self) -> None:
        self.coll.pop(self.id, None)

    async def update(self, patch: dict[str, Any]) -> None:
        self.coll[self.id].update(copy.deepcopy(patch))

    async def set(self, data: dict[str, Any]) -> None:
        self.coll[self.id] = copy.deepcopy(data)


class Query:
    def __init__(self, coll: dict[str, Any], flt: Any = None):
        self.coll, self.flt = coll, flt

    def where(self, filter: Any) -> "Query":  # noqa: A002 (firestore's own keyword)
        return Query(self.coll, filter)

    def limit(self, n: int) -> "Query":
        return self

    def document(self, doc_id: str) -> Doc:
        return Doc(self.coll, doc_id)

    async def stream(self):
        for doc_id, d in list(self.coll.items()):
            if self.flt is None or d.get(self.flt.field_path) == self.flt.value:
                yield Snap(doc_id, d, self.coll)


class FakeDB:
    def __init__(self) -> None:
        seed = json.loads(SEED.read_text())
        ids = {"customers": "id", "products": "id", "orders": "id", "subscriptions": "id", "policies": "id"}
        self.data = {c: {str(x[k]): copy.deepcopy(x) for x in seed[c]} for c, k in ids.items()}
        self.data["settings"] = {s["key"]: s for s in seed["settings"]}
        self.data["integrations"] = {i["connector"]: i for i in seed["integrations"]}
        self.limits = seed["limits"]

    def batch(self) -> "Batch":
        return Batch()

    def collection(self, name: str) -> Query:
        return Query(self.data.setdefault(name, {}))


class Batch:
    def __init__(self) -> None:
        self.ops: list[Any] = []

    def set(self, ref: Doc, data: dict[str, Any]) -> None:
        self.ops.append(ref.set(data))

    def delete(self, ref: Doc) -> None:
        self.ops.append(ref.delete())

    async def commit(self) -> None:
        for op in self.ops:
            await op
