"""Exercise Copilot (take over, run prepared action, human speech, hand back, no-human fallback)
without a Live session. Tools run in dry-run; Gemini Flash is real (brief + transcription, < $0.01).

    .venv/bin/python -m scripts.check_copilot
"""
from __future__ import annotations

import asyncio
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from types import SimpleNamespace

from app import analytics, calls, config, store
from app.hub import hub
from app.live_session import TOOLS, LiveCall

analytics.publish_audit = lambda entry: None
FAILS: list[str] = []


def expect(label: str, cond: bool, got: object = "") -> None:
    print(("  ok   " if cond else "  FAIL ") + label + ("" if cond else f"   got: {got}"))
    if not cond:
        FAILS.append(label)


class FakeWS:
    def __init__(self) -> None:
        self.text: list[str] = []
        self.audio = 0

    async def send_text(self, t: str) -> None:
        self.text.append(t)

    async def send_bytes(self, b: bytes) -> None:
        self.audio += len(b)

    async def close(self) -> None: ...


async def make_call(phone: str) -> LiveCall:
    c = LiveCall(FakeWS(), phone, dry_run=True)  # type: ignore[arg-type]
    c.pre = await store.preload(phone)
    c.customer_id = c.pre["customer"]["id"]
    c.lang = c.pre["customer"]["preferred_language"]
    calls.active[c.call_id] = c
    hub.calls[c.call_id] = c._summary()
    c.injected = []  # type: ignore[attr-defined]
    c.inject = lambda text: c.injected.append(text)  # type: ignore[method-assign]
    return c


async def tool(c: LiveCall, name: str, **args):
    return await TOOLS[name](tool_context=SimpleNamespace(session=SimpleNamespace(id=c.call_id)), **args)


def tts_24k(text: str, voice: str = "Rishi") -> bytes:
    d = Path(tempfile.mkdtemp())
    subprocess.run(["say", "-v", voice, "-o", str(d / "a.aiff"), text], check=True)
    subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@24000", "-c", "1", str(d / "a.aiff"), str(d / "a.wav")], check=True)
    with wave.open(str(d / "a.wav")) as w:
        return w.readframes(w.getnframes())


async def main() -> None:
    q = hub.subscribe()
    events: list[dict] = []

    def drain() -> None:
        while not q.empty():
            events.append(q.get_nowait())

    print("Priya · damaged refund ₹4,000 -> Copilot")
    p = await make_call("+919400000031")
    p.otp_verified = True
    p.turns += [
        {"turn_id": "t1", "role": "customer", "text": "Enoda box damaged-a vandhuchu, full refund venum, 4000 rupees.",
         "text_en": "My box arrived damaged, I want a full refund, 4000 rupees.", "ts": 0},
        {"turn_id": "t2", "role": "agent", "text": "Sorry Priya, naan check pannren.", "text_en": "Sorry Priya, let me check.", "ts": 0},
    ]
    res = await tool(p, "refund_order", order_id="3982", amount_inr=4000, reason="damaged")
    expect("refund ₹4,000 damaged -> handed to a human", res["status"] == "handed_to_human", res)
    expect("Copilot phase 'waiting', Saathi still speaking (mutes after her sentence)",
           p.copilot and p.copilot["phase"] == "waiting" and not p.ai_muted and p._mute_after_seq is not None, p.copilot)
    await asyncio.sleep(12)  # Flash brief (regional -> global fallback can take ~10 s)
    drain()
    briefs = [e for e in events if e.get("type") == "copilot_brief" and e.get("call_id") == p.call_id]
    b = briefs[-1] if briefs else {}
    print(f"       brief: {b.get('summary')!r}\n       reply: {b.get('suggested_reply')!r} | {b.get('suggested_policy')}")
    expect("Flash brief has a summary and a suggested reply", bool(b.get("summary")) and bool(b.get("suggested_reply")), b)
    expect("brief carries the prepared action (refund ₹4,000)", (b.get("prepared_action") or {}).get("tool") == "refund_order", b)

    listener = FakeWS()
    p.attach_listener(listener)
    await p.take_over(by="Asha")
    expect("take over -> phase active, Saathi muted, mute note sent", p.copilot["phase"] == "active" and p.ai_muted
           and "Stay completely silent" in p.injected[-1], p.injected[-1:])
    before = (p.ws.audio, listener.audio)
    await p._agent_audio(b"\0" * 4800)
    expect("while muted, Saathi's audio reaches neither caller nor listener", (p.ws.audio, listener.audio) == before)
    res = await tool(p, "create_ticket", summary="x", tags=["x"]) if "create_ticket" in TOOLS else {"status": "paused"}
    expect("tool call while a teammate has the call -> paused", res.get("status") == "paused", res)

    pcm = tts_24k("Priya ji, I have approved a full refund of four thousand rupees as a one time exception.")
    for i in range(0, len(pcm), 1920):
        await p.human_audio(pcm[i:i + 1920])
    for _ in range(30):  # ~1.2 s of silence, in real time, ends the utterance
        await p.human_audio(b"\0" * 1920)
        await asyncio.sleep(0.04)
    await asyncio.sleep(5)
    human = [t for t in p.turns if t["role"] == "human"]
    print(f"       teammate heard as: {human[-1]['text'] if human else None!r}")
    expect("teammate's speech relayed to the caller", p.ws.audio > before[0])
    expect("teammate's speech transcribed (role human)", bool(human) and "refund" in (human[-1].get("text_en") or human[-1]["text"]).lower(), human)

    ok, err = await p.run_prepared(by="Asha")
    expect("run prepared action -> refund done by the teammate", ok and p.copilot["actions"], (err, p.copilot.get("actions")))
    ok, err = await p.run_prepared(by="Asha")
    expect("prepared action cannot run twice", not ok, err)

    ok, err = await p.hand_back("Refund ₹4,000 approved as a one-time exception", by="Asha")
    note = p.injected[-1]
    expect("hand back -> autopilot, unmuted", ok and p.state == "autopilot" and not p.ai_muted, (err, p.state))
    expect("hand-back note has the decision, teammate words and actions", "one-time exception" in note
           and "Teammate:" in note and "Actions the teammate completed" in note, note[:400])
    await p._agent_audio(b"\0" * 4800)
    await asyncio.sleep(0.1)
    expect("after hand back Saathi is heard again", p.ws.audio > 0 and listener.audio > 0)

    print("No teammate free -> Saathi resumes")
    config.COPILOT_NO_HUMAN_S = 1.0
    r = await make_call("+919800000210")
    await r.handoff("Caller asked for a person", trigger="caller_request")
    await asyncio.sleep(1.5)
    expect("after the wait Saathi takes the call back and offers a callback",
           r.copilot["phase"] == "handed_back" and not r.ai_muted and "No teammate was free" in r.injected[-1], r.copilot)

    print("Supervisor takes over a calm call")
    s = await make_call("+919800000210")
    await s.take_over(by="Asha")
    expect("take over without a trigger -> Copilot active at once", s.state == "copilot" and s.copilot["phase"] == "active"
           and s.ai_muted, s.copilot)
    ok, err = await s.run_prepared()
    expect("nothing prepared -> run_prepared refused", not ok and err == "no prepared action", err)
    await s.hand_back("Nothing needed")

    print(f"\n{'ALL PASSED' if not FAILS else f'{len(FAILS)} FAILED'}  (Flash tokens {p.flash_tok_in}/{p.flash_tok_out})")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    asyncio.run(main())
