"""Test Call Lab runner: run personas against Saathi in a sandbox, score each call, keep the results.

    run_id = await runner.start(["p1", "p3"], engine="text", sop={"area": "refunds", "version": 2, "doc": {...}})
    runner.get(run_id) -> {run_id, status, engine, sop, results: [...], passed, total, cost_usd}

Engines: "text" (default; Gemini Flash plays both sides, seconds and cents per persona) and "voice"
(CLAUDE.md FR7: a second Gemini Live session plays the persona over audio). Tools always run in dry-run;
nothing real happens to orders or payments. A run can test a DRAFT SOP: it replaces the live SOP for that
area inside the test calls only.

Each persona result: {persona_id, name, detail, lang, call_id (once started; /ws/listen/{call_id} while a voice
call runs), status: queued|running|passed|failed|error, pass,
checks: [{label, ok, note, by: code|gemini}], median_latency_ms, cost_usd, duration_s, transcript,
tool_calls, error?}. Progress is pushed to subscribers (the SOP Manager chat) as it happens.
"""
from __future__ import annotations

import asyncio
import logging
import statistics
import time
import uuid
from typing import Any, Awaitable, Callable

from app import flash, store

from . import engine_text, engine_voice, personas, scoring

log = logging.getLogger("saathi.testlab")

RUNS: dict[str, dict[str, Any]] = {}
_listeners: dict[str, list[Callable[[dict[str, Any]], Awaitable[None] | None]]] = {}
VOICE_PARALLEL = 2
TEXT_PARALLEL = 4  # Flash quota: bursts of 7+ parallel agents hit 429s
MAX_PERSONAS = 8


class DailyLimit(ValueError):
    """Voice run would exceed today's voice-call cap."""


def get(run_id: str) -> dict[str, Any] | None:
    return RUNS.get(run_id)


def recent(limit: int = 10) -> list[dict[str, Any]]:
    return sorted(RUNS.values(), key=lambda r: r["created_at"], reverse=True)[:limit]


async def recent_all(limit: int = 10) -> list[dict[str, Any]]:
    """Runs in memory (incl. running ones) merged with finished runs in Firestore, so a restart keeps history."""
    from google.cloud import firestore
    by_id = {r["run_id"]: public(r) for r in recent(limit)}
    try:
        q = store.db().collection("testlab_runs").order_by("created_at", direction=firestore.Query.DESCENDING).limit(limit)
        async for d in q.stream():
            by_id.setdefault(d.id, d.to_dict())
    except Exception as e:
        log.warning("could not list stored test runs: %s", e)
    return sorted(by_id.values(), key=lambda r: r.get("created_at", 0), reverse=True)[:limit]


def subscribe(run_id: str, fn: Callable[[dict[str, Any]], Awaitable[None] | None]) -> None:
    _listeners.setdefault(run_id, []).append(fn)


async def _notify(run: dict[str, Any], event: dict[str, Any]) -> None:
    for fn in _listeners.get(run["run_id"], []):
        try:
            r = fn({"run_id": run["run_id"], **event})
            if asyncio.iscoroutine(r):
                await r
        except Exception:
            log.exception("testlab listener failed")


def summary(run: dict[str, Any]) -> dict[str, Any]:
    """The run without transcripts (for lists and live progress)."""
    return {**{k: v for k, v in run.items() if k != "results"},
            "results": [{k: v for k, v in r.items() if k not in ("transcript", "tool_calls")} for r in run["results"]]}


async def start(persona_ids: list[str], engine: str = "text", sop: dict[str, Any] | None = None,
                by: str = "console") -> str:
    """Queue a run and return its id at once; the run continues in the background.
    sop: {"area", "version", "doc"} to test a draft SOP version in place of the live one."""
    ids = [p for p in dict.fromkeys(persona_ids) if p in personas.BY_ID][:MAX_PERSONAS]
    if not ids:
        raise ValueError("no known personas")
    if engine not in ("text", "voice"):
        raise ValueError("engine must be 'text' or 'voice'")
    if engine == "voice":  # each persona is a voice call against the daily cap (app/guard.py)
        from app import guard
        if await guard.voice_left() < len(ids):
            raise DailyLimit(guard.limit_message())
        await guard.count_voice(len(ids), "testlab run")
    run_id = "tr_" + uuid.uuid4().hex[:6]
    run = {"run_id": run_id, "engine": engine, "mode": engine, "status": "running", "by": by, "created_at": int(time.time() * 1000),
           "sop": {"area": sop["area"], "version": sop.get("version")} if sop else None,
           "passed": 0, "total": len(ids), "cost_usd": 0.0,
           "results": [{**personas.public(personas.get(p)), "persona_id": p, "status": "queued", "pass": None, "checks": []}
                       for p in ids]}
    RUNS[run_id] = run
    overrides = {sop["area"]: {**sop["doc"], "area": sop["area"]}} if sop else None
    task = asyncio.create_task(_run(run, overrides))
    run["_task"] = task  # keep a reference; not serialised
    return run_id


async def _run(run: dict[str, Any], overrides: dict[str, dict[str, Any]] | None) -> None:
    engine = engine_voice if run["engine"] == "voice" else engine_text
    sem = asyncio.Semaphore(VOICE_PARALLEL if run["engine"] == "voice" else TEXT_PARALLEL)
    limits = (await store.config_snapshot())["limits"]

    async def one(res: dict[str, Any]) -> None:
        p = personas.get(res["persona_id"])
        async with sem:
            res["status"] = "running"
            await _notify(run, {"type": "persona_started", "persona_id": p["id"], "name": p["name"]})
            try:
                call = await engine.run(p, overrides, on_call=lambda cid: res.update(call_id=cid))
                checks = scoring.code_checks(p, call, limits)
                judged, ti, to = await scoring.judge(p, call)
                checks += judged
                if call.get("error"):
                    checks.append({"label": "Call completed", "ok": False, "note": call["error"], "by": "code"})
                ok = all(c["ok"] for c in checks)
                lat = call["latencies"]
                res.update(status="passed" if ok else "failed", checks=checks, duration_s=call["duration_s"],
                           median_latency_ms=int(statistics.median(lat)) if lat else None,
                           cost_usd=round(call["cost_usd"] + flash.cost_usd(ti, to), 4),
                           transcript=call["turns"], tool_calls=call["tool_calls"], copilot=call["copilot"])
                res["pass"] = ok
            except Exception as e:
                log.exception("persona %s crashed", p["id"])
                res.update(status="error", **{"pass": False}, error=f"{type(e).__name__}: {str(e)[:200]}",
                           checks=[{"label": "Call completed", "ok": False, "note": f"{type(e).__name__}", "by": "code"}])
            run["passed"] = sum(1 for r in run["results"] if r["pass"])
            run["cost_usd"] = round(sum(r.get("cost_usd") or 0 for r in run["results"]), 4)
            await _notify(run, {"type": "persona_done", "persona_id": p["id"], "name": p["name"], "pass": res["pass"],
                                "checks": res["checks"], "passed": run["passed"], "total": run["total"]})
            log.info("[testlab %s] %s %s (%s) $%.3f", run["run_id"], p["id"], res["status"],
                     "; ".join(f"{'✓' if c['ok'] else '!'} {c['label']}" for c in res["checks"]), res.get("cost_usd") or 0)

    await asyncio.gather(*(one(r) for r in run["results"]))
    run["status"] = "passed" if run["passed"] == run["total"] else "failed"
    run["finished_at"] = int(time.time() * 1000)
    log.info("[testlab %s] %s: %d/%d passed, $%.3f (%s engine%s)", run["run_id"], run["status"], run["passed"],
             run["total"], run["cost_usd"], run["engine"], f", SOP {run['sop']}" if run["sop"] else "")
    await _notify(run, {"type": "run_done", "status": run["status"], "passed": run["passed"], "total": run["total"],
                        "cost_usd": run["cost_usd"]})
    _listeners.pop(run["run_id"], None)
    try:
        await store.set_doc("testlab_runs", run["run_id"], {k: v for k, v in run.items() if not k.startswith("_")})
    except Exception:
        log.exception("could not store test run")


async def wait(run_id: str, timeout: float = 600) -> dict[str, Any]:
    run = RUNS[run_id]
    await asyncio.wait_for(asyncio.shield(run["_task"]), timeout=timeout)
    return run


def public(run: dict[str, Any], full: bool = True) -> dict[str, Any]:
    r = {k: v for k, v in run.items() if not k.startswith("_")}
    return r if full else summary(r)

