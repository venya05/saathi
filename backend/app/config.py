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

PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT", "saathi-prototype-516418")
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
AGENT_ENGINE_ID = os.getenv("AGENT_ENGINE_ID", "")

CALL_MAX_SECONDS = int(os.getenv("CALL_MAX_SECONDS", "300"))
CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if o.strip()]
AGENT_IDENTITY = os.getenv("AGENT_IDENTITY", "saathi-voice@desifuel")

# Hybrid end-of-speech: after this much caller silence the backend sends audio_stream_end
# so Gemini replies without waiting for its own VAD (measured: ~1.25 s -> ~0.9 s).
ENDPOINT_SILENCE_MS = int(os.getenv("ENDPOINT_SILENCE_MS", "380"))
# A burst shorter than this ("Mera...") is treated as a mid-sentence pause and needs a longer silence.
SHORT_UTTERANCE_MS = int(os.getenv("SHORT_UTTERANCE_MS", "800"))
SHORT_UTTERANCE_SILENCE_MS = int(os.getenv("SHORT_UTTERANCE_SILENCE_MS", "850"))

# Pricing assumptions (CLAUDE.md): Live audio $0.005/min in, $0.018/min out. Verify on the pricing page.
LIVE_USD_PER_MIN_IN = float(os.getenv("LIVE_USD_PER_MIN_IN", "0.005"))
LIVE_USD_PER_MIN_OUT = float(os.getenv("LIVE_USD_PER_MIN_OUT", "0.018"))
# Translation model text price per 1M tokens (assumed Flash rates; verify on the pricing page)
TRANSLATE_USD_PER_MTOK_IN = float(os.getenv("TRANSLATE_USD_PER_MTOK_IN", "0.30"))
TRANSLATE_USD_PER_MTOK_OUT = float(os.getenv("TRANSLATE_USD_PER_MTOK_OUT", "2.50"))
