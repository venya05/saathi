"""FastAPI entrypoint. Contract: docs/API.md.

/ws/call      customer audio (PCM16 16 kHz in, 24 kHz out) + caption/status events
/ws/console   supervisor events + actions (approve, whisper, take_over, hand_back)
/ws/listen/{call_id}  supervisor Listen / talk audio
/api/*        settings, integrations, approvals, calls, dashboard, insights, testlab
"""
from fastapi import FastAPI, WebSocket
from fastapi.middleware.cors import CORSMiddleware

from . import config

app = FastAPI(title="Saathi voice gateway")
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/healthz")
async def healthz():
    return {"ok": True, "model": config.LIVE_MODEL or None}


@app.websocket("/ws/call")
async def ws_call(ws: WebSocket):
    # Step 4: bridge to live_session.LiveCall
    await ws.accept()
    await ws.send_json({"type": "error", "message": "voice loop not implemented yet"})
    await ws.close()


@app.websocket("/ws/console")
async def ws_console(ws: WebSocket):
    await ws.accept()
    await ws.send_json({"type": "snapshot", "calls": [], "approvals": []})
    async for _ in ws.iter_text():
        pass
