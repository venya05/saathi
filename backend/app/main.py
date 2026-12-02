"""FastAPI entrypoint. Contract: docs/API.md.

/ws/call      customer audio (PCM16 16 kHz in, 24 kHz out) + caption/status events
/ws/console   supervisor events + actions (approve, whisper, take_over, hand_back)
/ws/listen/{call_id}  supervisor Listen / talk audio (day 4)
/api/*        settings, integrations, approvals, calls, dashboard, insights, testlab
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from . import config, store
from .hub import hub
from .live_session import LiveCall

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
    except Exception as e:
        log.warning("Firestore warm-up failed: %s", e)
    yield


app = FastAPI(title="Saathi voice gateway", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/healthz")
async def healthz():
    return {"ok": True, "model": config.LIVE_MODEL, "location": config.GEMINI_LOCATION, "vertex": config.USE_VERTEX}


@app.get("/api/customers/demo")
async def demo_customers():
    return await store.demo_customers()


@app.websocket("/ws/call")
async def ws_call(ws: WebSocket):
    await ws.accept()
    phone = ws.query_params.get("phone", "")
    if not phone:
        await ws.send_json({"type": "error", "message": "phone query param required"})
        await ws.close()
        return
    call = LiveCall(ws, phone, lang_hint=ws.query_params.get("lang"), dry_run=ws.query_params.get("dry_run") == "1",
                    prewarm=ws.query_params.get("prewarm") == "1")
    try:
        await call.run()
    except Exception:
        log.exception("call crashed")
        try:
            await ws.send_json({"type": "error", "message": "internal error"})
            await ws.close()
        except Exception:
            pass


@app.websocket("/ws/console")
async def ws_console(ws: WebSocket):
    await ws.accept()
    q = hub.subscribe()

    async def pump():
        while True:
            await ws.send_text(json.dumps(await q.get(), ensure_ascii=False))

    sender = asyncio.create_task(pump())
    try:
        await ws.send_text(json.dumps(hub.snapshot(), ensure_ascii=False))
        async for raw in ws.iter_text():
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            # Console actions (approve, whisper, take_over, hand_back...) arrive on days 3-4.
            await ws.send_json({"type": "ack", "req": msg.get("req"), "ok": False, "error": "not implemented yet"})
    except WebSocketDisconnect:
        pass
    finally:
        sender.cancel()
        hub.unsubscribe(q)
