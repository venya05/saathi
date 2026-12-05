"""End-to-end rehearsal of demo Call 1 (Ramesh, Hinglish) with a reactive synthetic caller.

    .venv/bin/python -m scripts.demo_call1 [--host localhost:8080] [--approve-after 2]

Caller speech is macOS `say` (Lekha, Hindi) generated on the fly; replies are picked from what
Saathi just said (pincode? OTP? confirm?). A console bot taps Approve on the approval card and we
measure Approve -> Saathi speaking again. One real Live session, < 2 minutes.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import subprocess
import tempfile
import time
import wave
from pathlib import Path

import websockets

FRAME, SILENCE = 1280, b"\0" * 1280
TMP = Path(tempfile.mkdtemp(prefix="saathi_call1_"))


def tts(text: str) -> bytes:
    """Hindi TTS -> 16 kHz mono PCM16."""
    n = len(list(TMP.iterdir()))
    aiff, wav = TMP / f"{n}.aiff", TMP / f"{n}.wav"
    subprocess.run(["say", "-v", "Lekha", "-o", str(aiff), text], check=True)
    subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", str(aiff), str(wav)], check=True)
    with wave.open(str(wav)) as w:
        return w.readframes(w.getnframes())


def spaced(d: str) -> str:
    return " ".join(d)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="localhost:8080")
    ap.add_argument("--approve-after", type=float, default=2.0)
    a = ap.parse_args()
    t0 = time.monotonic()
    ts = lambda: f"{time.monotonic() - t0:6.1f}s"  # noqa: E731
    st = {"otp": None, "otp_said": False, "pin_said": False, "confirmed": 0, "speaking": False, "first_audio": None,
          "turn_done": asyncio.Event(), "last_agent": "", "pending": False, "approved_at": None, "resume_ms": None,
          "followup": None, "done": False, "lat": [], "tools": []}

    async def console() -> None:
        async with websockets.connect(f"ws://{a.host}/ws/console") as c:
            async for raw in c:
                m = json.loads(raw)
                if m["type"] == "otp_sent":
                    print(f"{ts()}   [console] OTP sent ({m['code_masked']})")
                elif m["type"] == "tool_call" and m["status"] != "running":
                    st["tools"].append(f"{m['tool']}:{m['mode']}:{m['status']}")
                    print(f"{ts()}   [console] tool {m['tool']} · {m['mode']} · {m['status']} · {m.get('policy_id') or ''} {m.get('summary', '')}")
                elif m["type"] == "approval_requested":
                    st["pending"] = True
                    ap_ = m["approval"]
                    print(f"{ts()}   [console] APPROVAL CARD: {ap_['title']}: {ap_['from']} -> {ap_['to']} checks={[c['label'] for c in ap_['checks'] if c['ok']]}")
                    await asyncio.sleep(a.approve_after)
                    st["approved_at"] = time.monotonic()
                    await c.send(json.dumps({"type": "approve", "approval_id": ap_["approval_id"], "req": "r1"}))
                    print(f"{ts()}   [console] supervisor taps Approve")
                elif m["type"] == "ack":
                    print(f"{ts()}   [console] ack ok={m['ok']} {m.get('error') or ''}")
                elif m["type"] == "transcript" and m.get("text_en") and m["role"] == "customer":
                    print(f"{ts()}   [console] EN: {m['text_en']}")

    con = asyncio.create_task(console())
    await asyncio.sleep(0.3)
    async with websockets.connect(f"ws://{a.host}/ws/call?phone=%2B919800000210&prewarm=1", max_size=None) as ws:
        await ws.recv()  # ready
        await ws.send(json.dumps({"type": "start"}))

        async def recv() -> None:
            async for raw in ws:
                if isinstance(raw, bytes):
                    if not st["speaking"]:
                        st["speaking"], st["first_audio"] = True, time.monotonic()
                        if st["approved_at"] and st["resume_ms"] is None:
                            st["resume_ms"] = int((time.monotonic() - st["approved_at"]) * 1000)
                    continue
                m = json.loads(raw)
                if m["type"] == "caption" and not m["partial"]:
                    print(f"{ts()} {'SAATHI' if m['role'] == 'agent' else 'CALLER':7} {m['text']}")
                    if m["role"] == "agent":
                        st["last_agent"] = m["text"]
                elif m["type"] == "turn_complete":
                    if m["latency_ms"]:
                        st["lat"].append(m["latency_ms"])
                    st["speaking"] = False
                    st["turn_done"].set()
                elif m["type"] == "interrupted":
                    print(f"{ts()} -- interrupted {m['turn_id']}")
                    st["speaking"] = False
                elif m["type"] == "otp_sent":  # full code only on the customer socket (the SMS)
                    st["otp"] = m["code"]
                elif m["type"] == "followup":
                    print(f"{ts()} 📱 {m['channel']}: {m['text']}")
                    if m["channel"] != "sms":
                        st["followup"] = m["text"]
                elif m["type"] == "status":
                    print(f"{ts()} -- status {m['state']}")
                elif m["type"] in ("call_ended", "error"):
                    print(f"{ts()} -- {m}")

        rx = asyncio.create_task(recv())

        async def say(text: str) -> None:
            pcm = tts(text)
            print(f"{ts()} >> caller: {text}")
            for i in range(0, len(pcm), FRAME):
                await ws.send(pcm[i:i + FRAME])
                await asyncio.sleep(0.04)

        async def idle(cond, timeout: float) -> None:
            end = time.monotonic() + timeout
            while not cond() and time.monotonic() < end:
                await ws.send(SILENCE)
                await asyncio.sleep(0.04)

        await idle(lambda: st["turn_done"].is_set(), 15)  # greeting
        st["turn_done"].clear()
        await say("मेरा ऑर्डर कब आएगा?")
        await idle(lambda: st["speaking"] and time.monotonic() - st["first_audio"] > 1.2, 10)
        await say("रुको रुको, address change करना है, Indiranagar shift हो गया।")  # barge-in

        for _ in range(9):
            st["turn_done"].clear()
            await idle(lambda: st["turn_done"].is_set(), 20)
            await idle(lambda: False, 0.6)
            if st["pending"] and not st["approved_at"]:
                await idle(lambda: st["approved_at"] is not None, 10)
                continue
            if st["followup"] and st["approved_at"]:
                await say("बहुत बढ़िया, थैंक यू। बस इतना ही।")
                await idle(lambda: st["turn_done"].is_set(), 12)
                break
            said = st["last_agent"].lower()
            if st["otp"] and not st["otp_said"] and re.search(r"code|otp|sms|कोड", said):
                st["otp_said"] = True
                await say(f"कोड है {spaced(st['otp'])}")
            elif not st["pin_said"] and re.search(r"pin|पिन", said):
                st["pin_said"] = True
                await say("Indiranagar, Bengaluru. पिनकोड 5 6 0 0 3 8")
            elif re.search(r"\?|sahi|confirm|theek|ठीक|सही", said):
                st["confirmed"] += 1
                await say("हाँ जी, सही है।")
            elif not st["pending"]:
                await say("हाँ जी, आगे बताइए।")

        await ws.send(json.dumps({"type": "end"}))
        await asyncio.sleep(1.5)
        rx.cancel()
    await asyncio.sleep(2)
    con.cancel()
    print("\n=== Call 1 summary")
    print("tools:", st["tools"])
    print("latencies:", st["lat"], "median:", sorted(st["lat"])[len(st["lat"]) // 2] if st["lat"] else "-")
    print("approve -> Saathi speaking:", st["resume_ms"], "ms")
    print("follow-up:", st["followup"])


if __name__ == "__main__":
    asyncio.run(main())
