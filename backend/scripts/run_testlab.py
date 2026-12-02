"""Run Test Call Lab personas from the command line (same runner as /api/testlab/run).

    .venv/bin/python -m scripts.run_testlab                       # all personas, text engine
    .venv/bin/python -m scripts.run_testlab p1 p3 --engine voice  # chosen personas over audio (2 Live sessions each)
    .venv/bin/python -m scripts.run_testlab --sop refunds@v2      # test a draft SOP version (related personas)
    .venv/bin/python -m scripts.run_testlab p1 -v                 # also print transcripts and tool calls
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[2]))

from app import analytics, store  # noqa: E402
from testlab import personas, runner  # noqa: E402


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("persona_ids", nargs="*")
    ap.add_argument("--engine", default="text", choices=["text", "voice"])
    ap.add_argument("--sop", help="area@vN of a draft to test")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--no-bq", action="store_true", help="don't publish test audit rows to BigQuery")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s", datefmt="%H:%M:%S")
    for n in ("google_adk", "google.adk", "google_genai", "httpx", "websockets", "saathi.live", "saathi.permissions",
              "saathi.approvals", "saathi.copilot", "saathi.triggers"):
        logging.getLogger(n).setLevel(logging.WARNING)
    if a.no_bq:
        analytics.publish_audit = lambda e: None

    sop = None
    if a.sop:
        area, v = a.sop.split("@v")
        doc = await store.get_doc("sop_versions", a.sop)
        if not doc:
            sys.exit(f"no SOP version {a.sop}")
        sop = {"area": area, "version": int(v), "doc": doc}
    ids = a.persona_ids or (personas.for_sop(sop["area"]) if sop else [p["id"] for p in personas.PERSONAS])
    run_id = await runner.start(ids, engine=a.engine, sop=sop, by="cli")
    run = await runner.wait(run_id)

    print(f"\n=== {run_id}: {run['passed']} of {run['total']} passed · {a.engine} engine · ${run['cost_usd']:.3f}")
    for r in run["results"]:
        lat = f" · median {r['latency_median_ms']} ms" if r.get("latency_median_ms") else ""
        print(f"\n{'PASS' if r['pass'] else 'FAIL'}  {r['persona_id']} {r['name']}  ({r.get('duration_s')} s · ${r.get('cost_usd', 0):.3f}{lat})")
        for c in r["checks"]:
            print(f"   {'✓' if c['ok'] else '!'} {c['label']}: {c['note']}  [{c['by']}]")
        if a.verbose or not r["pass"]:
            for t in r.get("transcript") or []:
                print(f"      {t['role']:8} {t['text']}" + (" [interrupted]" if t.get("interrupted") else ""))
            print("      tools:", ", ".join(f"{tc['tool']}:{tc.get('mode')}:{tc['status']}" for tc in r.get("tool_calls") or []
                                         if tc["status"] != "running"))
    sys.exit(0 if run["passed"] == run["total"] else 1)


if __name__ == "__main__":
    asyncio.run(main())
