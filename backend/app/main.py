"""FastAPI entrypoint. Contract: docs/API.md.

/ws/call      customer audio (PCM16 16 kHz in, 24 kHz out) + caption/status events
/ws/console   supervisor events + actions (approve, whisper, take_over, hand_back)
/ws/listen/{call_id}  supervisor Listen / talk audio (day 4)
/api/*        settings, integrations, approvals, calls, dashboard, insights, testlab
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
import sys
import time
import uuid
from typing import Any
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from . import (approvals, call_history, calls, config, copilot, dashboard, demo_reset, guard, permissions, recording,
               sop_api, sops, store)
from .hub import hub
from .live_session import LiveCall

# testlab/ (and later sop_manager/) live next to backend/ in the repo; in the container they sit next to app/.
_ROOT = Path(__file__).resolve().parents[2]
if (_ROOT / "testlab").is_dir() and str(_ROOT) not in sys.path:
    sys.path.append(str(_ROOT))
from testlab import personas as tl_personas, runner as tl_runner, sandbox as tl_sandbox  # noqa: E402
from sop_manager.chat import SopChat, ws_role  # noqa: E402
from . import insights_api  # noqa: E402  (imports insights_agent/ from the repo root)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%H:%M:%S")
for noisy in ("google_adk", "google.adk", "google_genai", "httpx", "websockets"):
    logging.getLogger(noisy).setLevel(logging.WARNING)
log = logging.getLogger("saathi")

@asynccontextmanager
async def lifespan(_: FastAPI):
    # Warm the Firestore gRPC channel + credentials so the first call's preload isn't cold.
    try:
        t = time.monotonic()
        await store.glossary_terms()
        log.info("warmed Firestore in %d ms", (time.monotonic() - t) * 1000)
        async for d in store.db().collection("testlab_personas").stream():
            tl_personas.add(d.to_dict())
    except Exception as e:
        log.warning("Firestore warm-up failed: %s", e)
    yield


app = FastAPI(title="Saathi voice gateway", lifespan=lifespan)
app.include_router(sop_api.router)
app.include_router(insights_api.router)
app.add_exception_handler(sops.SopError, sop_api.sop_error_handler)  # type: ignore[arg-type]


@app.exception_handler(StarletteHTTPException)
async def http_error(_: Request, e: StarletteHTTPException) -> JSONResponse:
    """Every error is { "error": "message" } (docs/API.md), not FastAPI's { "detail": ... }."""
    body = {"error": e.detail if isinstance(e.detail, str) else str(e.detail)}
    if e.status_code in (401, 429):  # demo guards (guard.py)
        body["code"] = "access_code" if e.status_code == 401 else "daily_limit"
    return JSONResponse(body, status_code=e.status_code, headers=getattr(e, "headers", None))


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, e: RequestValidationError) -> JSONResponse:
    errs = e.errors()
    msg = "; ".join(f"{'.'.join(str(x) for x in er.get('loc', [])[1:]) or 'body'}: {er.get('msg')}" for er in errs[:3])
    return JSONResponse({"error": msg or "invalid request", "code": "invalid"}, status_code=422)
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")  # Cloud Run's front end reserves /healthz (Google 404 page), so the deployed page uses this
@app.get("/healthz")
async def healthz():
    return {"ok": True, "model": config.LIVE_MODEL, "location": config.GEMINI_LOCATION, "vertex": config.USE_VERTEX}


@app.get("/api/customers/demo")
async def demo_customers():
    return await store.demo_customers()


@app.websocket("/ws/call")
async def ws_call(ws: WebSocket):
    await ws.accept()
    if not await guard.ws_code_ok(ws):
        return
    if await guard.voice_left() <= 0:
        await guard.ws_reject(ws, "daily_limit", guard.limit_message(), 4429)
        return
    q = ws.query_params
    if q.get("sandbox") == "1":  # "Call Saathi yourself" (testlab/sandbox.py): dry-run, given SOP version, scored after
        try:
            call = await tl_sandbox.prepare(ws, q.get("customer_id", ""), q.get("sop_area", ""), q.get("sop_version", ""),
                                            lang=q.get("lang"), prewarm=q.get("prewarm") == "1")
        except tl_sandbox.SandboxError as e:
            await ws.send_json({"type": "error", "code": "invalid", "message": str(e)})
            await ws.close()
            return
        call.on_begin, call.on_end = tl_sandbox.started, tl_sandbox.finish
    else:
        phone = q.get("phone", "")
        if not phone:
            await ws.send_json({"type": "error", "message": "phone query param required"})
            await ws.close()
            return
        call = LiveCall(ws, phone, lang_hint=q.get("lang"), dry_run=q.get("dry_run") == "1",
                        prewarm=q.get("prewarm") == "1")
    try:
        await call.run()
    except Exception:
        log.exception("call crashed")
        if call.sandbox:
            tl_sandbox.cleanup(call)
        try:
            await ws.send_json({"type": "error", "message": "internal error"})
            await ws.close()
        except Exception:
            pass


@app.websocket("/ws/console")
async def ws_console(ws: WebSocket):
    await ws.accept()
    if not await guard.ws_code_ok(ws):  # the console can take over calls and talk to callers
        return
    q = hub.subscribe()
    conn: dict = {"q": q, "role": None, "name": None}  # set by {"type": "hello", "role", "name"}

    async def pump():
        while True:
            await ws.send_text(json.dumps(await q.get(), ensure_ascii=False))

    sender = asyncio.create_task(pump())
    try:
        await ws.send_text(json.dumps(hub.snapshot(), ensure_ascii=False))
        for ev in hub.replay():
            await ws.send_text(json.dumps(ev, ensure_ascii=False))
        async for raw in ws.iter_text():
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            ok, err = await console_action(msg, conn)
            if msg.get("type") == "agent_audio" and ok:
                continue  # audio frames: ack only errors
            await ws.send_json({"type": "ack", "req": msg.get("req"), "ok": ok, "error": err})
    except WebSocketDisconnect:
        pass
    finally:
        sender.cancel()
        hub.unsubscribe(q)


CONSOLE_ROLES = ("supervisor", "agent", "manager")
MAX_WHISPER_AUDIO_S = 30


def _pcm(msg: dict) -> tuple[bytes, int]:
    """base64 PCM16 mono from a console message -> (bytes, sample rate)."""
    rate = int(msg.get("rate") or 24000)
    if rate not in (16000, 24000):
        raise ValueError("rate must be 16000 or 24000")
    data = base64.b64decode(msg.get("audio") or "", validate=True)
    if len(data) % 2:
        data = data[:-1]
    return data, rate


async def console_action(msg: dict, conn: dict | None = None) -> tuple[bool, str | None]:
    conn = conn if conn is not None else {}
    t = msg.get("type")
    if t == "hello":
        role, name = (msg.get("role") or "supervisor").strip().lower(), (msg.get("name") or "").strip()[:40]
        if role not in CONSOLE_ROLES or not name:
            return False, f"hello needs a name and a role ({' | '.join(CONSOLE_ROLES)})"
        conn.update(role=role, name=name)
        if conn.get("q") is not None:
            hub.identify(conn["q"], role, name)
        return True, None
    if t in ("approve", "reject"):
        return await approvals.resolve(msg.get("approval_id", ""), "approved" if t == "approve" else "rejected",
                                       by="supervisor", reason=msg.get("reason", ""))
    call = calls.get(msg.get("call_id", ""))
    if call is None:
        return False, "call not found"
    by = (conn.get("name") or msg.get("by") or "Supervisor").strip()[:40]
    if t in ("whisper", "whisper_audio"):
        return await whisper(call, msg, by, conn.get("role") or "supervisor")
    if t in ("agent_audio", "say"):
        owner = call.taken_over_by()
        if not owner:
            return False, "take over the call first"
        if owner.casefold() != by.casefold():
            return False, f"only {owner}, who took over, can speak on this call"
        if t == "say":
            text = (msg.get("text") or "").strip()[:500]
            if not text:
                return False, "empty text"
            ok, err = await call.say(text, by)
            if ok:
                permissions.audit_note(call, "say", "caller", by, f"{by} had Saathi say {len(text)} chars", call.mask(text))
            return ok, err
        try:
            pcm, rate = _pcm(msg)
        except (ValueError, binascii.Error) as e:
            return False, f"bad audio: {e}"
        if rate != 24000:
            pcm = copilot.up_16k_to_24k(pcm)
        await call.human_audio(pcm)
        return True, None
    if t == "take_over":
        await call.take_over(by=by)
        return True, None
    if t == "run_prepared":
        return await call.run_prepared(by=by)
    if t == "hand_back":
        return await call.hand_back((msg.get("note") or "").strip()[:500], by=by)
    if t == "end_call":
        call.end_reason = "agent_closed"
        call.queue.close()
        await call.ws.close()
        return True, None
    return False, f"unknown action '{t}'"


async def whisper(call: Any, msg: dict, by: str, role: str) -> tuple[bool, str | None]:
    """Private whisper. target "saathi": a note to the AI (text, or voice transcribed by Flash). target "agent": only
    to the console of the person who took over the call; never to the caller or Saathi. Every whisper is audited."""
    target = (msg.get("target") or "saathi").strip().lower()
    if target not in ("saathi", "agent"):
        return False, "target must be 'saathi' or 'agent'"
    audio = msg.get("type") == "whisper_audio"
    text, pcm, rate = (msg.get("text") or "").strip()[:1000], b"", 24000
    if audio:
        try:
            pcm, rate = _pcm(msg)
        except (ValueError, binascii.Error) as e:
            return False, f"bad audio: {e}"
        secs = len(pcm) / (rate * 2)
        if secs < 0.3:
            return False, "whisper audio too short"
        if secs > MAX_WHISPER_AUDIO_S:
            return False, f"whisper audio longer than {MAX_WHISPER_AUDIO_S} s"
    elif not text:
        return False, "empty whisper"
    ts = int(time.time() * 1000)

    if target == "agent":
        owner = call.taken_over_by()
        if not owner:
            return False, "nobody has taken over this call"
        ev = {"type": "whisper", "call_id": call.call_id, "from": by, "from_role": role, "target": "agent", "ts": ts}
        if audio:
            ev.update(audio=msg.get("audio"), rate=rate, duration_s=round(len(pcm) / (rate * 2), 1))
        else:
            ev["text"] = call.mask(text)
        if hub.send_to(owner, ev) == 0:
            return False, f"{owner}'s console is not connected (it must send hello with name '{owner}')"
        what = f"{ev['duration_s']} s of audio" if audio else f"{len(text)} chars"
        call.note_event("whisper", by, f"voice note, {ev['duration_s']} s" if audio else text, target="agent", to=owner)
        permissions.audit_note(call, "whisper", f"agent:{owner}", by, f"whisper {by} -> {owner}: {what}",
                               "" if audio else call.mask(text))
        return True, None

    if audio:  # to Saathi: transcribe first (Flash), so the AI gets text and the audit has it
        r = await copilot.transcribe(call, pcm, rate)
        text = (r.get("text") or "").strip()
        if not text:
            return False, "could not hear any words in the whisper"
    masked = call.mask(text)
    call.whisper_to_saathi(text, by)
    hub.publish({"type": "transcript", "call_id": call.call_id, "turn_id": f"w{ts}", "role": "system",
                 "text": f"Whisper to Saathi from {by}: {masked}", "partial": False, "ts": ts})
    permissions.audit_note(call, "whisper", "saathi", by, f"whisper {by} -> Saathi ({'voice' if audio else 'text'}, "
                                                          f"{len(text)} chars)", masked)
    return True, None


@app.websocket("/ws/listen/{call_id}")
async def ws_listen(ws: WebSocket, call_id: str):
    """Supervisor audio (docs/API.md §3): receive the call as PCM16 24 kHz; while the call is in Copilot
    and taken over, send the supervisor's mic as PCM16 24 kHz and it is relayed to the caller."""
    await ws.accept()
    if not await guard.ws_code_ok(ws):  # hears the call and, during Take over, talks to the caller
        return
    call = calls.get(call_id)
    if call is None:
        await ws.close(code=4404)
        return
    call.attach_listener(ws)
    try:
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                break
            if msg.get("bytes"):
                await call.human_audio(msg["bytes"])
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        call.detach_listener(ws)


@app.websocket("/ws/sop")
async def ws_sop(ws: WebSocket):
    """Train Saathi chat (FR8, docs/API.md §3b): JSON messages + binary PCM16 16 kHz voice notes."""
    await ws.accept()
    if not await guard.ws_code_ok(ws):
        return
    q = dict(ws.query_params)
    out_lock = asyncio.Lock()

    async def send(m: dict) -> None:
        async with out_lock:
            try:
                await ws.send_text(json.dumps(m, ensure_ascii=False))
            except Exception:
                pass  # socket gone; background test results are still stored on the version

    chat = SopChat(send, by=(q.get("by") or "Agent").strip()[:40], role=ws_role(q), area=q.get("area"))
    await chat.start()
    tasks: set[asyncio.Task] = set()
    try:
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                break
            if msg.get("bytes"):
                chat.add_audio(msg["bytes"])
            elif msg.get("text"):
                try:
                    data = json.loads(msg["text"])
                except ValueError:
                    continue
                t = asyncio.create_task(chat.handle(data))  # keep reading (voice frames, buttons) while the agent thinks
                tasks.add(t)
                t.add_done_callback(tasks.discard)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        for t in tasks:
            t.cancel()
        chat.close()


# ---------------------------------------------------------------- REST: settings, integrations, approvals, audit
MODES = ("auto", "approval", "copilot", "off")


class ModeIn(BaseModel):
    mode: str


class ConnectedIn(BaseModel):
    connected: bool


@app.post("/api/demo/reset", dependencies=[Depends(guard.require_code)])
async def post_demo_reset(force: str = "", x_saathi_role: str | None = Header(None), x_saathi_name: str | None = Header(None)):
    """Back to the seed state for the demo customers (app/demo_reset.py). Managers only."""
    by, role = sop_api.who(x_saathi_role, x_saathi_name)
    if role != "manager":
        raise HTTPException(403, "Only a manager can reset the demo (X-Saathi-Role: manager).")
    if hub.calls and force not in ("1", "true"):
        raise HTTPException(409, "A call is live; reset after it ends (or add ?force=1).")
    return await demo_reset.reset(by)


@app.get("/api/settings")
async def get_settings():
    cfg = await store.config_snapshot()
    rows = sorted(cfg["settings"].values(), key=lambda s: SETTINGS_ORDER.index(s["key"]) if s["key"] in SETTINGS_ORDER else 99)
    return {"tools": [{k: r[k] for k in ("key", "label", "tool", "mode")} for r in rows if r.get("visible", True)],
            "limits": cfg["limits"], "published_at": cfg["limits"].get("published_at")}


SETTINGS_ORDER = ["get_orders", "search_policy", "update_address", "create_return", "skip_subscription", "pause_subscription",
                  "cancel_subscription", "add_to_next_box", "refund_small", "refund_large", "damaged_item",
                  "create_cod_order", "send_payment_link", "send_replacement", "change_payment"]


@app.put("/api/settings/tools/{key}", dependencies=[Depends(guard.require_code)])
async def put_mode(key: str, body: ModeIn):
    if body.mode not in MODES:
        raise HTTPException(400, f"mode must be one of {MODES}")
    if not await store.get_doc("settings", key):
        raise HTTPException(404, f"unknown action '{key}'")
    row = await store.set_mode(key, body.mode)
    log.info("SETTINGS %s -> %s", key, body.mode)
    return row


@app.put("/api/settings/limits", dependencies=[Depends(guard.require_code)])
async def put_limits(patch: dict):
    allowed = {"refund_auto_max_inr", "retention_discount_max_inr", "cod_max_inr", "otp_required_for", "dispute_words",
               "human_cost_per_resolved_inr"}
    bad = set(patch) - allowed
    if bad:
        raise HTTPException(400, f"cannot change {sorted(bad)}")
    if "refund_auto_max_inr" in patch and not (0 <= int(patch["refund_auto_max_inr"]) <= 100000):
        raise HTTPException(400, "refund_auto_max_inr out of range")
    if "human_cost_per_resolved_inr" in patch and not (0 < float(patch["human_cost_per_resolved_inr"]) <= 10000):
        raise HTTPException(400, "human_cost_per_resolved_inr out of range")
    return await store.update_limits(patch)


@app.post("/api/settings/publish", dependencies=[Depends(guard.require_code)])
async def publish_settings():
    ts = int(time.time() * 1000)
    await store.update_limits({"published_at": ts})
    return {"published_at": ts}


@app.get("/api/integrations")
async def get_integrations():
    cfg = await store.config_snapshot()
    order = ["store", "subscriptions", "payments", "shipping", "messaging", "helpdesk"]
    return sorted(cfg["integrations"].values(), key=lambda i: order.index(i["connector"]) if i["connector"] in order else 99)


@app.put("/api/integrations/{connector}", dependencies=[Depends(guard.require_code)])
async def put_integration(connector: str, body: ConnectedIn):
    if not await store.get_doc("integrations", connector):
        raise HTTPException(404, f"unknown connector '{connector}'")
    row = await store.set_connected(connector, body.connected)
    log.info("INTEGRATION %s -> %s", connector, "connected" if body.connected else "disconnected")
    return row


@app.get("/api/approvals", dependencies=[Depends(guard.require_code)])
async def get_approvals(status: str = "pending"):
    return approvals.pending() if status == "pending" else list(hub.approvals.values())


@app.get("/api/calls", dependencies=[Depends(guard.require_code)])
async def get_calls(limit: int = call_history.LIMIT_DEFAULT, cursor: str = "", q: str = "", status: str = ""):
    """Call history from Firestore, newest first (app/call_history.py). ?status=live: the live calls (CallSummary[])."""
    if status == "live":
        return list(hub.calls.values())
    try:
        return await call_history.list_calls(limit, cursor, q)
    except call_history.CursorError as e:
        raise HTTPException(400, str(e))


@app.get("/api/calls/{call_id}", dependencies=[Depends(guard.require_code)])
async def get_call(call_id: str):
    c = await call_history.get_call(call_id)
    if not c:
        raise HTTPException(404, "No such call")
    return c


@app.get("/api/calls/{call_id}/recording", dependencies=[Depends(guard.require_code)])
async def get_call_recording(call_id: str):
    """10-minute signed URL for the call's recording (Opus/OGG in Cloud Storage); 404 if there is none."""
    if not call_id.replace("_", "").isalnum():
        raise HTTPException(404, "No recording for this call")
    url = await recording.signed_url(call_id)
    if not url:
        raise HTTPException(404, "No recording for this call")
    return {"call_id": call_id, "url": url, "expires_in_s": recording.SIGNED_URL_MINUTES * 60,
            "content_type": recording.CONTENT_TYPE}


@app.get("/api/audit", dependencies=[Depends(guard.require_code)])
async def get_audit(call_id: str = "", limit: int = 50):
    rows = [d.to_dict() async for d in store.db().collection("audit").order_by("ts", direction="DESCENDING").limit(500).stream()]
    if call_id:
        rows = [r for r in rows if r["call_id"] == call_id]
    return rows[:limit]


@app.get("/api/dashboard")
async def get_dashboard(range: str = "today", real_only: str = ""):  # noqa: A002 (query name from the API contract)
    if range not in dashboard.RANGES:
        raise HTTPException(400, f"range must be one of {list(dashboard.RANGES)}")
    return await dashboard.get(range, real_only=real_only.strip().lower() in ("1", "true", "yes"))


# ---------------------------------------------------------------- REST: Test Call Lab (FR7)
class TestRunIn(BaseModel):
    persona_ids: list[str] | None = None   # default: all personas (or those related to `sop`)
    engine: str = "text"                    # "text" (fast, cheap) | "voice" (two Live sessions per persona)
    mode: str | None = None                 # same as engine ("text" | "voice"); wins when both are sent
    sop: dict | None = None                 # {"area": "refunds", "version": 2}: test that draft instead of the live SOP


@app.get("/api/testlab/personas")
async def testlab_personas():
    return [tl_personas.public(p) for p in tl_personas.PERSONAS]


class PersonaIn(BaseModel):
    name: str                               # "Late delivery, Hindi"
    scenario: str                           # what the caller wants and how they behave
    lang: str | None = None                 # hinglish | hindi | tamil-english | english (default: the customer's)
    phone: str | None = None                # a seeded customer; default: one who speaks `lang`
    gender: str | None = None               # picks the persona's voice for voice runs
    detail: str | None = None
    sops: list[str] | None = None           # SOP areas it exercises (SOP drafts for these areas run it)
    judge: list[str] | None = None          # transcript checks for Gemini; sensible defaults if empty
    expect: dict | None = None              # optional code checks (see testlab/personas.py)
    by: str | None = None


@app.post("/api/testlab/personas", dependencies=[Depends(guard.require_code)])
async def testlab_persona_create(body: PersonaIn):
    if not body.name.strip() or not body.scenario.strip():
        raise HTTPException(400, "name and scenario are required")
    if body.lang and body.lang not in tl_personas.LANG_LABELS:
        raise HTTPException(400, f"lang must be one of {sorted(tl_personas.LANG_LABELS)}")
    demo = await store.demo_customers()
    pick = [c for c in demo if c["phone"] == body.phone] if body.phone else \
        [c for c in demo if body.lang and c.get("lang") == body.lang] or demo
    if not pick:
        raise HTTPException(400, "unknown phone; use one from /api/customers/demo")
    customer = (await store.preload(pick[0]["phone"]))["customer"]
    p = tl_personas.make_custom("c_" + uuid.uuid4().hex[:6], body.model_dump(), customer)
    await store.set_doc("testlab_personas", p["id"], p)
    tl_personas.add(p)
    return tl_personas.public(p)


@app.delete("/api/testlab/personas/{pid}", dependencies=[Depends(guard.require_code)])
async def testlab_persona_delete(pid: str):
    if not tl_personas.remove(pid):
        raise HTTPException(404, "no custom persona with that id (built-in personas can't be deleted)")
    await store.db().collection("testlab_personas").document(pid).delete()
    return {"deleted": pid}


@app.post("/api/testlab/run", dependencies=[Depends(guard.require_code)])
async def testlab_run(body: TestRunIn):
    sop = None
    if body.sop:
        area, version = body.sop.get("area"), body.sop.get("version")
        doc = await store.get_doc("sop_versions", f"{area}@v{version}")
        if not doc:
            raise HTTPException(404, f"no SOP version {area}@v{version}")
        sop = {"area": area, "version": version, "doc": doc}
    ids = body.persona_ids or (tl_personas.for_sop(sop["area"]) if sop else [p["id"] for p in tl_personas.PERSONAS])
    engine = (body.mode or body.engine or "text").lower()
    if engine not in ("text", "voice"):
        raise HTTPException(400, 'mode must be "text" or "voice"')
    try:
        run_id = await tl_runner.start(ids, engine=engine, sop=sop)
    except tl_runner.DailyLimit as e:
        raise HTTPException(429, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"run_id": run_id, "persona_ids": ids, "engine": engine, "mode": engine}


@app.get("/api/testlab/runs")
async def testlab_runs(limit: int = 10):
    limit = max(1, min(limit, 50))
    return [tl_runner.summary(r) for r in await tl_runner.recent_all(limit)]


@app.get("/api/testlab/runs/{run_id}")
async def testlab_run_get(run_id: str):
    run = tl_runner.get(run_id) or await store.get_doc("testlab_runs", run_id)
    if not run:
        raise HTTPException(404, "unknown run")
    return tl_runner.public(run) if "_task" in run else run

