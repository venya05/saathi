"""Call recording: one mono 16 kHz track, sources placed on the call's timeline, Saathi cut at barge-in."""
from __future__ import annotations

import io

import numpy as np
import soundfile as sf

from app import recording
from app.recording import RATE, Recorder


def tone(seconds: float, rate: int, amp: int = 1000) -> bytes:
    return (np.ones(int(seconds * rate)) * amp).astype("<i2").tobytes()


def test_sources_are_placed_by_time_and_mixed():
    r = Recorder(t0=100.0)
    r.add_live("caller", tone(1.0, 16000, 1000), 16000, t=101.0)        # caller spoke 0-1 s
    r.add_playback(tone(0.5, 24000, 2000), 24000, t=101.5)               # Saathi from 1.5 s (24 kHz in)
    r.add_playback(tone(0.5, 24000, 2000), 24000, t=101.6)               # burst: queued right after, not overlapped
    r.add_live("human", tone(0.5, 24000, 500), 24000, t=104.0)          # teammate 3.5-4 s
    m = r.mix()
    assert len(m) == 4 * RATE
    assert m[int(0.5 * RATE)] == 1000 and m[int(1.2 * RATE)] == 0
    assert m[int(1.6 * RATE)] == 2000 and m[int(2.4 * RATE)] == 2000 and m[int(2.6 * RATE)] == 0
    assert m[int(3.7 * RATE)] == 500


def test_barge_in_cuts_what_the_caller_never_heard():
    r = Recorder(t0=0.0)
    r.add_playback(tone(3.0, 24000, 2000), 24000, t=1.0)  # Gemini sent 3 s at once at 1 s
    r.add_live("caller", tone(0.5, 16000, 1000), 16000, t=2.5)  # caller barges in at 2 s
    r.cut_playback(2.0)
    m = r.mix()
    assert m[int(1.5 * RATE)] == 2000
    assert m[int(2.2 * RATE)] == 1000          # only the caller after the cut
    assert len(m) == int(2.5 * RATE)           # the unheard 2 s of Saathi are gone
    r.add_playback(tone(0.2, 24000, 3000), 24000, t=2.6)  # her next turn starts fresh at its arrival
    assert r.segs["saathi"][-1][0] == int(2.6 * RATE)


def test_mix_clips_and_encodes_to_opus():
    r = Recorder(t0=0.0)
    r.add_live("caller", tone(1.0, 16000, 30000), 16000, t=1.0)
    r.add_playback(tone(1.0, 24000, 30000), 24000, t=0.0)
    m = r.mix()
    assert m.max() == 32767  # clipped, not wrapped
    data = recording.encode(m)
    back, rate = sf.read(io.BytesIO(data), dtype="int16")
    assert rate == RATE and abs(len(back) - len(m)) < RATE // 10


async def test_save_without_bucket_or_audio_is_a_no_op(monkeypatch):
    monkeypatch.setattr(recording.config, "RECORDINGS_BUCKET", "")
    assert await recording.save(Recorder(0.0), "call_x") is None
    monkeypatch.setattr(recording.config, "RECORDINGS_BUCKET", "b")
    assert await recording.save(Recorder(0.0), "call_x") is None   # nothing recorded
    assert await recording.save(None, "call_x") is None


async def test_save_uploads_ogg(monkeypatch):
    monkeypatch.setattr(recording.config, "RECORDINGS_BUCKET", "saathi-recordings-test")
    up = {}
    monkeypatch.setattr(recording, "_upload", lambda cid, data: up.update(cid=cid, data=data))
    r = Recorder(0.0)
    r.add_live("caller", tone(2.0, 16000), 16000, t=2.0)
    info = await recording.save(r, "call_ab12")
    assert info["path"] == "gs://saathi-recordings-test/call_ab12.ogg" and info["duration_s"] == 2.0
    assert up["cid"] == "call_ab12" and up["data"][:4] == b"OggS"
