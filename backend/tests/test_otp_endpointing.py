"""While an OTP is pending, pauses between digits (~1 s) must not end the caller's turn; normal afterwards."""
from __future__ import annotations

import array
import time
from types import SimpleNamespace

from app import config
from app.live_session import Endpointer, LiveCall

FRAME_S = 0.02  # 20 ms frames of PCM16 16 kHz


def frame(level: int) -> bytes:
    return array.array("h", [level, -level] * 160).tobytes()


def feed(ep: Endpointer, script: list[tuple[float, int]], t0: float = 0.0) -> list[tuple[float, str]]:
    """script = [(seconds, level)], level 3000 = speech, 50 = quiet. Returns [(t, event)]."""
    out, t = [], t0
    for dur, level in script:
        for _ in range(round(dur / FRAME_S)):
            t += FRAME_S
            ev = ep.feed(frame(level), t)
            if ev:
                out.append((round(t, 2), ev))
    return out


# "four eight two ... nine one three": digits spoken in bursts with ~1 s pauses between them
DIGITS = [(0.5, 50), (0.9, 3000), (1.0, 50), (0.9, 3000), (1.0, 50), (0.9, 3000), (2.0, 50)]


def endpointer() -> Endpointer:
    return Endpointer(config.ENDPOINT_SILENCE_MS, config.SHORT_UTTERANCE_SILENCE_MS, config.SHORT_UTTERANCE_MS)


def test_without_otp_a_1s_pause_ends_the_turn():
    events = [e for _, e in feed(endpointer(), DIGITS)]
    assert events.count("end") == 3  # each pause ended the turn: the code would be cut into pieces


def test_with_otp_pending_pauses_between_digits_do_not_end_the_turn():
    ep = endpointer()
    ep.hold_s = config.OTP_SILENCE_MS / 1000
    events = feed(ep, DIGITS)
    assert [e for _, e in events] == ["start", "end"]
    last_voice = 0.5 + 0.9 + 1.0 + 0.9 + 1.0 + 0.9
    assert abs(events[-1][0] - last_voice - config.OTP_SILENCE_MS / 1000) < 0.05


def test_otp_silence_is_about_1500_ms_and_server_vad_waits_at_least_as_long():
    assert 1400 <= config.OTP_SILENCE_MS <= 1700
    assert config.SERVER_VAD_SILENCE_MS >= config.OTP_SILENCE_MS
    assert config.ENDPOINT_SILENCE_MS < 500  # normal turns stay fast


def _call(**otp) -> SimpleNamespace:
    c = SimpleNamespace(otp=otp or None, otp_verified=False)
    c.otp_pending = lambda: LiveCall.otp_pending(c)
    return c


def test_otp_pending_states():
    now = time.time()
    assert not _call().otp_pending()                                   # no code sent
    assert _call(expires=now + 300, attempts=0).otp_pending()          # sent, being read out
    assert _call(expires=now + 300, attempts=2).otp_pending()          # one wrong try: reading again
    assert not _call(expires=now - 1, attempts=0).otp_pending()        # expired -> normal
    assert not _call(expires=now + 300, attempts=3).otp_pending()      # locked -> normal
    c = _call(expires=now + 300, attempts=1)
    c.otp_verified = True
    assert not c.otp_pending()                                         # verified -> normal
