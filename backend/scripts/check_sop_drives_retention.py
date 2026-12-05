"""Behaviour comes from the SOP (6 Dec): the same cancelling caller (persona p3, accepts a skip if offered) against
two subscriptions SOPs, with Saathi's real agent on the Test Call Lab text engine (tools dry-run, ~Rs 5 of Flash):
  1. seed v2 (ask the reason -> too much product: offer skip/pause)  -> expect skip/pause, no cancellation
  2. an SOP with no offers ("cancel at once")                         -> expect cancel_subscription, no skip/pause

    .venv/bin/python -m scripts.check_sop_drives_retention
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[2]))

from app import analytics, demo_reset  # noqa: E402
from testlab import engine_text, personas  # noqa: E402

NO_OFFERS = {"area": "subscriptions", "version": 99, "status": "draft", "title": "Cancel at once",
             "group": "Subscriptions", "when_to_use": "Caller wants to cancel a subscription.",
             "steps": ["When a customer wants to cancel, do not ask why and make no offers: call cancel_subscription "
                       "at once with reason 'other'. Settings decide if it runs, needs approval or goes to a teammate."],
             "allowed_tools": ["cancel_subscription"], "handoff_rules": [], "policies": ["POL-SUB-02"]}


def tools_used(log: dict) -> list[str]:
    return [f"{t['tool']}:{t.get('status')}" for t in log["tool_calls"] if t.get("status") != "running"]


async def main() -> int:
    analytics.publish_audit = lambda e: None  # keep test rows out of BigQuery
    v2 = next(s for s in demo_reset.load_seed()["sops"] if s["area"] == "subscriptions" and s["status"] == "live")
    p3 = personas.BY_ID["p3"]
    ok = True
    for label, sop, want, never in [
        ("seed SOP v2", {**v2, "status": "draft"}, {"skip_subscription", "pause_subscription"}, {"cancel_subscription"}),
        ("SOP with no offers", NO_OFFERS, {"cancel_subscription"}, {"skip_subscription", "pause_subscription"}),
    ]:
        log = await engine_text.run(p3, sop_overrides={"subscriptions": sop})
        used = tools_used(log)
        names = {u.split(":")[0] for u in used}
        good = bool(names & want) and not (names & never)
        ok &= good
        print(f"{'PASS' if good else 'FAIL'}  {label}: tools {used}")
        for t in log["turns"]:
            print(f"      {t['role']:8} {(t.get('text') or '')[:110]}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
