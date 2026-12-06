"""Call recordings: what the caller heard and said, as one mono track with real timing kept.

Three sources, placed on one 16 kHz timeline that starts when the call starts (LiveCall.t_start, the same zero
as every transcript turn's `offset_ms`):
  - caller mic (16 kHz), placed by arrival time
  - Saathi (24 kHz from Gemini), placed as the caller's player plays it: queued back to back from arrival, and cut
    at a barge-in (the player is flushed there, so the caller never heard the rest)
  - the teammate's mic during Take over (24 kHz), placed by arrival time
Muted Saathi audio (Copilot) never reached the caller, so it is not recorded.

At call end the track is mixed (numpy), encoded to Opus/OGG (soundfile/libsndfile) and uploaded to
gs://saathi-recordings-<project>/<call_id>.ogg (asia-south1, deleted after 30 days by the bucket's lifecycle rule;
only the backend service account has access). GET /api/calls/{id}/recording hands out a 10-minute signed URL.
Test Call Lab text runs have no audio and are never recorded; voice runs and sandbox calls are.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import io
import logging
import time
from typing import Any

from . import config

log = logging.getLogger("saathi.recording")

RATE = 16000
CONTENT_TYPE = "audio/ogg"
SIGNED_URL_MINUTES = 10


def bucket_name() -> str:
    return config.RECORDINGS_BUCKET


def blob_name(call_id: str) -> str:
    return f"{call_id}.ogg"


class Recorder:
    def __init__(self, t0: float) -> None:
        self.t0 = t0
        self.segs: dict[str, list[list[Any]]] = {"caller": [], "saathi": [], "human": []}  # [pos16k, pcm, rate]
        self.cursor = {k: 0 for k in self.segs}  # next free 16 kHz sample per source

    def _pos(self, t: float) -> int:
        return max(0, int((t - self.t0) * RATE))

    @staticmethod
    def _len16(pcm: bytes, rate: int) -> int:
        return (len(pcm) // 2) * RATE // rate

    def add_live(self, src: str, pcm: bytes, rate: int, t: float) -> None:
        """A real-time stream (caller, teammate): the chunk ends about when it arrives."""
        if not pcm:
            return
        n = self._len16(pcm, rate)
        pos = max(self.cursor[src], self._pos(t) - n)
        self.segs[src].append([pos, pcm, rate])
        self.cursor[src] = pos + n

    def add_playback(self, pcm: bytes, rate: int, t: float) -> None:
        """Saathi: Gemini sends faster than real time; the caller's player plays chunks back to back."""
        if not pcm:
            return
        pos = max(self.cursor["saathi"], self._pos(t))
        self.segs["saathi"].append([pos, pcm, rate])
        self.cursor["saathi"] = pos + self._len16(pcm, rate)

    def cut_playback(self, t: float) -> None:
        """Barge-in / mute: the player was flushed at t; whatever was queued after it was never heard."""
        cut = self._pos(t)
        kept = []
        for pos, pcm, rate in self.segs["saathi"]:
            if pos >= cut:
                continue
            n = self._len16(pcm, rate)
            if pos + n > cut:
                keep_src = (cut - pos) * rate // RATE
                pcm = pcm[: keep_src * 2]
            kept.append([pos, pcm, rate])
        self.segs["saathi"] = kept
        self.cursor["saathi"] = min(self.cursor["saathi"], cut)

    def empty(self) -> bool:
        return not any(self.segs.values())

    def mix(self) -> Any:
        """-> int16 numpy array, 16 kHz mono."""
        import numpy as np
        end = 0
        parts = []
        for src in self.segs.values():
            for pos, pcm, rate in src:
                a = np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype="<i2").astype(np.float32)
                if rate != RATE and len(a):
                    n = len(a) * RATE // rate
                    a = np.interp(np.arange(n) * (rate / RATE), np.arange(len(a)), a)
                parts.append((pos, a))
                end = max(end, pos + len(a))
        out = np.zeros(end, dtype=np.float32)
        for pos, a in parts:
            out[pos:pos + len(a)] += a
        return np.clip(out, -32768, 32767).astype(np.int16)


def encode(samples: Any) -> bytes:
    import soundfile as sf
    buf = io.BytesIO()
    sf.write(buf, samples, RATE, format="OGG", subtype="OPUS")
    return buf.getvalue()


_client = None


def _storage():
    global _client
    if _client is None:
        from google.cloud import storage
        _client = storage.Client(project=config.PROJECT)
    return _client


def _upload(call_id: str, data: bytes) -> None:
    blob = _storage().bucket(bucket_name()).blob(blob_name(call_id))
    blob.upload_from_string(data, content_type=CONTENT_TYPE)


async def save(rec: Recorder | None, call_id: str) -> dict[str, Any] | None:
    """Mix, encode, upload. -> {path, duration_s, bytes, format} or None. Never raises."""
    if rec is None or rec.empty() or not bucket_name():
        return None
    t = time.monotonic()
    try:
        samples = await asyncio.to_thread(rec.mix)
        data = await asyncio.to_thread(encode, samples)
        await asyncio.to_thread(_upload, call_id, data)
    except Exception as e:
        log.warning("[%s] recording not saved: %s", call_id, repr(e)[:200])
        return None
    info = {"path": f"gs://{bucket_name()}/{blob_name(call_id)}", "duration_s": round(len(samples) / RATE, 1),
            "bytes": len(data), "format": "ogg/opus"}
    log.info("[%s] recording saved: %s (%.1f s, %d KB) in %d ms", call_id, info["path"], info["duration_s"],
             len(data) // 1024, (time.monotonic() - t) * 1000)
    return info


def _signed_url(call_id: str) -> str | None:
    blob = _storage().bucket(bucket_name()).blob(blob_name(call_id))
    if not blob.exists():
        return None
    kw: dict[str, Any] = {"version": "v4", "expiration": dt.timedelta(minutes=SIGNED_URL_MINUTES), "method": "GET",
                          "response_type": CONTENT_TYPE}
    # Cloud Run credentials have no private key: sign through IAM signBlob as the backend service account. The
    # storage client's token only has storage scopes (signBlob answered 403 ACCESS_TOKEN_SCOPE_INSUFFICIENT, 6 Dec),
    # so use a cloud-platform token for the signing call.
    import google.auth
    import google.auth.transport.requests
    creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    creds.refresh(google.auth.transport.requests.Request())
    email = getattr(creds, "service_account_email", None)
    kw.update(service_account_email=email if email and "@" in email else config.BACKEND_SA, access_token=creds.token)
    return blob.generate_signed_url(**kw)


async def signed_url(call_id: str) -> str | None:
    if not bucket_name():
        return None
    return await asyncio.to_thread(_signed_url, call_id)
