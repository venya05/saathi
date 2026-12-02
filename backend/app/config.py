"""Environment-driven settings. Loads ../.env in local dev; Cloud Run injects env + Secret Manager."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT", "saathi-prototype-516418")
REGION = os.getenv("GOOGLE_CLOUD_LOCATION", "asia-south1")
LIVE_MODEL = os.getenv("LIVE_MODEL", "")
FLASH_MODEL = os.getenv("FLASH_MODEL", "gemini-flash-latest")
PUBSUB_TOPIC = os.getenv("PUBSUB_TOPIC", "saathi-calls")
BQ_DATASET = os.getenv("BQ_DATASET", "saathi")
BQ_TABLE = os.getenv("BQ_TABLE", "calls")
AGENT_ENGINE_ID = os.getenv("AGENT_ENGINE_ID", "")
CALL_MAX_SECONDS = int(os.getenv("CALL_MAX_SECONDS", "300"))
CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if o.strip()]
AGENT_IDENTITY = os.getenv("AGENT_IDENTITY", "saathi-voice@desifuel")
