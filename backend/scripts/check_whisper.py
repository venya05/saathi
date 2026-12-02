"""Exercise Take over audio + "say" and targeted whispers on /ws/console's action handler, without a Live session.
Tools run in dry-run; Gemini Flash is real only for the voice whisper transcription (< $0.01).

    .venv/bin/python -m scripts.check_whisper
"""
from __future__ import annotations

import asyncio
import base64
import json
import time

from app import analytics, calls
from app.hub import hub
from app.main import console_action
from scripts.check_copilot import FAILS, expect, make_call, tts_24k

analytics.publish_audit = lambda entry: None


def drain(q: asyncio.Queue) -> list[dict]:
    out = []
    while not q.empty():
        out.append(q.get_nowait())
    return out


def b64(pcm: bytes) -> str:
    return base64.b64encode(pcm).decode()


async def main() -> None:
    asha_q, ravi_q = hub.subscribe(), hub.subscribe()
    asha = {"q": asha_q, "role": None, "name": None}
    ravi = {"q": ravi_q, "role": None, "name": None}

    print("hello")
    ok, err = await console_action({"type": "hello", "role": "agent"}, asha)
    expect("hello without a name -> refused", not ok, err)
    ok, _ = await console_action({"type": "hello", "role": "agent", "name": "Asha"}, asha)
    ok2, _ = await console_action({"type": "hello", "role": "supervisor", "name": "Ravi"}, ravi)
    expect("hello agent Asha + supervisor Ravi", ok and ok2 and hub.who[asha_q]["name"] == "Asha")

    c = await make_call("+919800000210")
    cid = c.call_id
    print(f"Ramesh call {cid}")

    ok, err = await console_action({"type": "whisper", "call_id": cid, "target": "agent", "text": "check #4417"}, ravi)
    expect("whisper to agent before anyone took over -> refused", not ok and "nobody" in (err or ""), err)
    ok, err = await console_action({"type": "say", "call_id": cid, "text": "Namaste"}, asha)
    expect("say before take over -> refused", not ok, err)

    ok, _ = await console_action({"type": "take_over", "call_id": cid}, asha)
    expect("Asha takes over (by = hello name)", ok and c.taken_over_by() == "Asha", c.copilot)
    drain(asha_q), drain(ravi_q)

    # A. agent voice -> caller
    before = c.ws.audio
    pcm = tts_24k("Ramesh ji, main Asha bol rahi hoon, aapka order kal aa jayega.")
    for i in range(0, len(pcm), 4800):
        ok, err = await console_action({"type": "agent_audio", "call_id": cid, "audio": b64(pcm[i:i + 4800])}, asha)
        if not ok:
            break
    expect("agent_audio from Asha reaches the caller's socket", ok and c.ws.audio - before >= len(pcm) - 4800, (err, c.ws.audio - before))
    ok, err = await console_action({"type": "agent_audio", "call_id": cid, "audio": b64(pcm[:4800])}, ravi)
    expect("agent_audio from Ravi (didn't take over) -> refused", not ok and "Asha" in (err or ""), err)
    ok, err = await console_action({"type": "agent_audio", "call_id": cid, "audio": "%%%"}, asha)
    expect("bad base64 -> refused", not ok and "bad audio" in (err or ""), err)
    ok, _ = await console_action({"type": "agent_audio", "call_id": cid, "audio": b64(pcm[:3200]), "rate": 16000}, asha)
    expect("16 kHz agent_audio accepted (upsampled)", ok)

    # A. say: Saathi speaks the text word for word, then is muted again
    c.injected.clear()
    ok, err = await console_action({"type": "say", "call_id": cid, "text": "Aapka refund 2 din mein aa jayega."}, asha)
    expect("say -> Saathi unmuted for one turn with the exact words",
           ok and not c.ai_muted and c._mute_after_seq is not None and any("Say exactly: Aapka refund 2 din mein aa jayega." in t for t in c.injected),
           (err, c.ai_muted, c.injected))
    expect("say audited", any(e.get("type") == "audit" and e["entry"]["tool"] == "say" for e in drain(ravi_q)))
    await c._mute_now()  # (the real call re-mutes after her turn ends; the fallback timer does it too)
    expect("muted again after the say turn", c.ai_muted)

    # B. whisper to the agent who took over: only Asha's console, never caller or Saathi
    c.injected.clear()
    caller_msgs = len(c.ws.text)
    drain(asha_q), drain(ravi_q)
    ok, err = await console_action({"type": "whisper", "call_id": cid, "target": "agent",
                                    "text": "Offer the replacement first, OTP 482913 is not needed"}, ravi)
    a_ev, r_ev = drain(asha_q), drain(ravi_q)
    w = [e for e in a_ev if e.get("type") == "whisper"]
    expect("whisper to agent delivered to Asha's console", ok and len(w) == 1 and w[0]["from"] == "Ravi", (err, a_ev))
    expect("...with the OTP-looking number masked", w and "482913" not in w[0]["text"], w)
    expect("...not to Ravi's (other) console", not [e for e in r_ev if e.get("type") == "whisper"], r_ev)
    expect("...never to the caller", len(c.ws.text) == caller_msgs, c.ws.text[caller_msgs:])
    expect("...never to Saathi", not c.injected, c.injected)
    aud = [e["entry"] for e in r_ev if e.get("type") == "audit"]
    expect("...audited without the text in the broadcast", aud and aud[0]["action_key"] == "agent:Asha" and "Offer" not in aud[0]["reason"], aud)
    ok, _ = await console_action({"type": "whisper_audio", "call_id": cid, "target": "agent", "audio": b64(pcm)}, ravi)
    w = [e for e in drain(asha_q) if e.get("type") == "whisper"]
    expect("voice whisper to agent forwarded as audio to Asha", ok and w and w[0].get("audio") and w[0]["duration_s"] > 1, w[:1])

    # B. whisper to Saathi (call handed back so she is live)
    await console_action({"type": "hand_back", "call_id": cid, "note": "Asha confirmed the ETA"}, asha)
    c.injected.clear()
    c.agent_turn, c._caller_ep_speaking = None, False
    t0 = time.monotonic()
    ok, _ = await console_action({"type": "whisper", "call_id": cid, "target": "saathi", "text": "Mention the 10% loyalty offer"}, ravi)
    await asyncio.sleep(0.3)
    hit = [t for t in c.injected if "loyalty" in t]
    expect("text whisper to Saathi applied at once when the line is quiet", ok and hit and "act on it now" in hit[0], c.injected)
    expect("...note keeps OTP/approvals/Settings in force", hit and "OTP verification, approvals and Settings" in hit[0])

    c.injected.clear()
    c._caller_ep_speaking = True  # caller talking: wait up to 3 s, then queue it for the next reply
    ok, _ = await console_action({"type": "whisper", "call_id": cid, "target": "saathi", "text": "Ask for the pincode"}, ravi)
    await asyncio.sleep(1.0)
    expect("whisper waits while the caller is speaking", ok and not c.injected, c.injected)
    c._caller_ep_speaking = False
    await asyncio.sleep(0.3)
    expect("...applied within 3 s once the caller goes silent", any("pincode" in t for t in c.injected), c.injected)

    c.injected.clear()
    voice = tts_24k("Tell him the delivery is tomorrow evening.")
    drain(ravi_q)
    ok, err = await console_action({"type": "whisper_audio", "call_id": cid, "target": "saathi", "audio": b64(voice)}, ravi)
    await asyncio.sleep(0.5)
    hit = [t for t in c.injected if "private note" in t]
    expect("voice whisper to Saathi transcribed by Flash and applied", ok and hit and "tomorrow" in hit[0].lower(), (err, c.injected))
    aud = [e["entry"] for e in drain(ravi_q) if e.get("type") == "audit"]
    expect("...audited (voice)", aud and "voice" in aud[0]["reason"], aud)
    ok, err = await console_action({"type": "whisper", "call_id": cid, "target": "boss", "text": "x"}, ravi)
    expect("unknown target -> refused", not ok, err)

    calls.active.pop(cid, None)
    print(f"\n{'ALL PASSED' if not FAILS else f'{len(FAILS)} FAILED'}  (total {time.monotonic() - t0:.1f}s)")


if __name__ == "__main__":
    asyncio.run(main())
