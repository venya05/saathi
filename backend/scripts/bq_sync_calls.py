"""Load every call record in Firestore `calls` (seeded + live) into BigQuery saathi.calls (load job: free).

    .venv/bin/python -m scripts.bq_sync_calls        # replaces the table contents with Firestore's

Live calls also stream in through Pub/Sub as they finish; Firestore is the source of truth, so a resync
loses nothing. Run it after `scripts.seed` so the Insights agent sees the synthetic history.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from google.cloud import bigquery

sys.path.append(str(Path(__file__).resolve().parents[1]))
from app import analytics, config, store  # noqa: E402


async def main() -> None:
    rows = [analytics.call_row(d.to_dict()) async for d in store.db().collection("calls").stream()]
    schema_path = Path(__file__).resolve().parents[2] / "infra" / "schemas" / "calls.json"
    client = bigquery.Client(project=config.PROJECT)
    job = client.load_table_from_json(
        rows, f"{config.PROJECT}.{config.BQ_DATASET}.{config.BQ_TABLE}",
        job_config=bigquery.LoadJobConfig(schema=client.schema_from_json(str(schema_path)),
                                          write_disposition="WRITE_TRUNCATE"))
    job.result()
    print(f"loaded {len(rows)} calls into {config.BQ_DATASET}.{config.BQ_TABLE}")


if __name__ == "__main__":
    asyncio.run(main())
