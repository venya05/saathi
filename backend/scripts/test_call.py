"""Scripted caller for /ws/call: streams WAV files (16 kHz mono PCM16) in real time, the way the
browser does, and prints captions, latency and interruptions. Also listens on /ws/console.

    .venv/bin/python -m scripts.test_call q1.wav q2.wav [--phone +919800000210] [--barge-in]
        [--hangup abrupt|end] [--save out.wav]

--barge-in: start sending the next utterance 1 s after Saathi starts answering (tests interruption).
--hangup abrupt: drop the socket without saying goodbye (tests that the Live session closes).
Keep runs short: each one is a real (billed) Live session.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import time
import wave

import websockets

FRAME = 1280  # 40 ms at 16 kHz PCM16
SILENCE = b"\0" * FRAME


def read_wav(path: str) -> bytes:
    with wave.open(path) as w:
        assert w.getframerate() == 16000 and w.getnchannels() == 1 and w.getsampwidth() == 2, f"{path}: need 16 kHz mono PCM16"
        return w.readframes(w.getnframes())


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("wavs", nargs="+")
    ap.add_argument("--phone", default="+919800000210")
    ap.add_argument("--host", default="localhost:8080")
    ap.add_argument("--barge-in", action="store_true")
    ap.add_argument("--hangup", choices=["abrupt", "end"], default="end")
    ap.add_argument("--save")
    ap.add_argument("--prewarm", type=float, default=0, help="pre-warm for N seconds, then send start")
    a = ap.parse_args()

    t0 = time.monotonic()
    ts = lambda: f"{time.monotonic() - t0:6.2f}s"  # noqa: E731
    state = {"agent_speaking": False, "first_audio_at": None, "turn_done": asyncio.Event(), "audio": bytearray(), "latencies": []}

    async def console() -> None:
        async with websockets.connect(f"ws://{a.host}/ws/console") as c:
            async for raw in c:
                m = json.loads(raw)
                if m["type"] == "transcript" and m.get("text_en"):
                    print(f"{ts()}   [console] {m['role']:8} {m.get('lang', ''):13} EN: {m['text_en']}")
                elif m["type"] == "call_ended":
                    print(f"{ts()}   [console] call_ended cost=${m.get('cost_usd')} duration={m.get('duration_s')}s")

    con = asyncio.create_task(console())
    await asyncio.sleep(0.3)

    qs = f"phone={a.phone.replace('+', '%2B')}" + ("&prewarm=1" if a.prewarm else "")
    async with websockets.connect(f"ws://{a.host}/ws/call?{qs}", max_size=None) as ws:

        async def recv() -> None:
            async for raw in ws:
                if isinstance(raw, bytes):
                    if not state["agent_speaking"]:
                        state["agent_speaking"], state["first_audio_at"] = True, time.monotonic()
                        if not state.get("greeted"):
                            state["greeted"] = True
                            print(f"{ts()} -- greeting first audio {int((time.monotonic() - state['start_at']) * 1000)} ms after start")
                    state["audio"] += raw
                    continue
                m = json.loads(raw)
                t = m["type"]
                if t == "caption" and not m["partial"]:
                    print(f"{ts()} {m['role'].upper():8} {m['text']}")
                elif t == "turn_complete":
                    print(f"{ts()} -- turn_complete {m['turn_id']} latency={m['latency_ms']} ms")
                    if m["latency_ms"] is not None:
                        state["latencies"].append(m["latency_ms"])
                    state["agent_speaking"] = False
                    state["turn_done"].set()
                elif t == "interrupted":
                    print(f"{ts()} -- INTERRUPTED {m['turn_id']}")
                    state["agent_speaking"] = False
                elif t in ("call_started", "language", "status", "call_ended", "error"):
                    print(f"{ts()} -- {m}")

        if a.prewarm:
            m = json.loads(await ws.recv())
            print(f"{ts()} -- {m}")
            await asyncio.sleep(a.prewarm)
            state["start_at"] = time.monotonic()
            await ws.send(json.dumps({"type": "start"}))
            print(f"{ts()} >> start")
        else:
            state["start_at"] = time.monotonic()
        rx = asyncio.create_task(recv())

        async def stream(pcm: bytes) -> None:
            for i in range(0, len(pcm), FRAME):
                await ws.send(pcm[i:i + FRAME])
                await asyncio.sleep(0.04)

        async def silence_until(cond, timeout: float) -> None:
            end = time.monotonic() + timeout
            while not cond() and time.monotonic() < end:
                await ws.send(SILENCE)
                await asyncio.sleep(0.04)

        # wait for the opening line to finish
        await silence_until(lambda: state["turn_done"].is_set(), 15)
        for i, path in enumerate(a.wavs):
            state["turn_done"].clear()
            print(f"{ts()} >> caller says {path}")
            await stream(read_wav(path))
            last = i == len(a.wavs) - 1
            if a.barge_in and not last:
                await silence_until(lambda: state["first_audio_at"] and state["agent_speaking"] and time.monotonic() - state["first_audio_at"] > 1.0, 10)
                print(f"{ts()} >> barging in")
                continue
            await silence_until(lambda: state["turn_done"].is_set(), 15)
            await silence_until(lambda: False, 0.5)

        if a.hangup == "end":
            await ws.send(json.dumps({"type": "end"}))
            await asyncio.sleep(1.5)
        else:
            print(f"{ts()} >> dropping the socket abruptly")
        rx.cancel()
    await asyncio.sleep(2.5)  # let the console print call_ended
    con.cancel()

    if state["latencies"]:
        print(f"latencies: {state['latencies']}  median={sorted(state['latencies'])[len(state['latencies']) // 2]} ms")
    if a.save:
        with wave.open(a.save, "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000)
            w.writeframes(bytes(state["audio"]))
        print("saved", a.save)


if __name__ == "__main__":
    asyncio.run(main())
