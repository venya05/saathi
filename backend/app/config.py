"""Environment-driven settings. Loads ../.env in local dev; Cloud Run injects env + Secret Manager."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

USE_VERTEX = os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "FALSE").upper() in ("1", "TRUE", "YES")
if USE_VERTEX:
    # genai would otherwise prefer the API key; on Vertex we authenticate with ADC.
    os.environ.pop("GOOGLE_API_KEY", None)
    os.environ.pop("GEMINI_API_KEY", None)

# Agent Runtime sets GOOGLE_CLOUD_PROJECT to the project NUMBER, and Firestore then can't find the (default)
# database, so deployed agents pass the id as SAATHI_PROJECT.
PROJECT = os.getenv("SAATHI_PROJECT") or os.getenv("GOOGLE_CLOUD_PROJECT", "saathi-prototype-516418")
GEMINI_LOCATION = os.getenv("GOOGLE_CLOUD_LOCATION", "asia-south1")
RUN_REGION = os.getenv("RUN_REGION", "asia-south1")

LIVE_MODEL = os.getenv("LIVE_MODEL", "gemini-3.8-live")
FLASH_MODEL = os.getenv("FLASH_MODEL", "gemini-3.5-flash")
TRANSLATE_MODEL = os.getenv("TRANSLATE_MODEL", "gemini-3.5-flash")
VOICE_NAME = os.getenv("VOICE_NAME", "Kore")

PUBSUB_TOPIC = os.getenv("PUBSUB_TOPIC", "saathi-calls")
PUBSUB_AUDIT_TOPIC = os.getenv("PUBSUB_AUDIT_TOPIC", "saathi-audit")
BQ_DATASET = os.getenv("BQ_DATASET", "saathi")
BQ_TABLE = os.getenv("BQ_TABLE", "calls")
AGENT_ENGINE_ID = os.getenv("AGENT_ENGINE_ID", "")  # Memory Bank + Sessions (empty = local memory fallback)
AGENT_ENGINE_LOCATION = os.getenv("AGENT_ENGINE_LOCATION", "asia-south1")
# Call recordings (app/recording.py): Cloud Storage bucket, empty = don't record (local dev). Deploy sets
# saathi-recordings-<project>. BACKEND_SA signs the 10-minute recording URLs through IAM on Cloud Run.
RECORDINGS_BUCKET = os.getenv("RECORDINGS_BUCKET", "").strip()
BACKEND_SA = os.getenv("BACKEND_SA", f"saathi-backend@{PROJECT}.iam.gserviceaccount.com")

CALL_MAX_SECONDS = int(os.getenv("CALL_MAX_SECONDS", "360"))  # 6-minute cap per voice call
DEMO_ACCESS_CODE = os.getenv("DEMO_ACCESS_CODE", "").strip()  # empty = no code (local dev); see guard.py
VOICE_CALLS_PER_DAY = int(os.getenv("VOICE_CALLS_PER_DAY", "40"))  # customer calls + Test Call Lab voice personas
CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if o.strip()]
AGENT_IDENTITY = os.getenv("AGENT_IDENTITY", "saathi-voice@nutripunch")

# Hybrid end-of-speech: after this much caller silence the backend sends audio_stream_end
# so Gemini replies without waiting for its own VAD (measured: ~1.25 s -> ~0.9 s).
ENDPOINT_SILENCE_MS = int(os.getenv("ENDPOINT_SILENCE_MS", "380"))
# A burst shorter than this ("Mera...") is treated as a mid-sentence pause and needs a longer silence.
SHORT_UTTERANCE_MS = int(os.getenv("SHORT_UTTERANCE_MS", "800"))
SHORT_UTTERANCE_SILENCE_MS = int(os.getenv("SHORT_UTTERANCE_SILENCE_MS", "850"))
# While an OTP is pending (sent, not verified, not expired/locked) the caller reads 6 digits with pauses between
# them, so end of turn needs this much silence instead.
OTP_SILENCE_MS = int(os.getenv("OTP_SILENCE_MS", "1500"))
# Gemini's own VAD (the backstop) can't be changed mid-session, so it must wait at least OTP_SILENCE_MS, or it
# would end the turn between digits. Normal turns are unaffected: the endpointer ends them after ENDPOINT_SILENCE_MS.
SERVER_VAD_SILENCE_MS = int(os.getenv("SERVER_VAD_SILENCE_MS", str(max(OTP_SILENCE_MS, 800))))
# Copilot: if no teammate takes over within this many seconds, Saathi comes back and offers a callback.
COPILOT_NO_HUMAN_S = float(os.getenv("COPILOT_NO_HUMAN_S", "45"))

# Pricing, USD per 1M tokens, from cloud.google.com/vertex-ai/generative-ai/pricing (checked 2 Dec 2026).
# Gemini 3.8 Live API, non-global (asia-south1). Live bills EVERY turn for all tokens in the session
# context window (past turns are re-billed), so cost comes from Gemini's per-turn usage metadata.
LIVE_USD_PER_MTOK_IN_TEXT = float(os.getenv("LIVE_USD_PER_MTOK_IN_TEXT", "0.75"))
LIVE_USD_PER_MTOK_IN_AUDIO = float(os.getenv("LIVE_USD_PER_MTOK_IN_AUDIO", "3.00"))
LIVE_USD_PER_MTOK_OUT_TEXT = float(os.getenv("LIVE_USD_PER_MTOK_OUT_TEXT", "4.50"))   # response, reasoning, transcription
LIVE_USD_PER_MTOK_OUT_AUDIO = float(os.getenv("LIVE_USD_PER_MTOK_OUT_AUDIO", "12.00"))
AUDIO_TOKENS_PER_S = 25  # "Audio: 25 tokens / second of audio"
# Gemini 3.5 Flash (translation, summaries, scoring, SOP drafts). Non-global $1.65 / $9.90; global is
# $1.50 / $9.00. We price everything at the non-global rate (upper bound; some calls fall back to global).
FLASH_USD_PER_MTOK_IN = float(os.getenv("FLASH_USD_PER_MTOK_IN", "1.65"))
FLASH_USD_PER_MTOK_OUT = float(os.getenv("FLASH_USD_PER_MTOK_OUT", "9.90"))  # output incl. thinking tokens
