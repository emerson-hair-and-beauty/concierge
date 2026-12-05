import os
from pathlib import Path

from dotenv import load_dotenv

# The keys file stays at app/.env, one folder above this file.
load_dotenv(Path(__file__).resolve().parents[1] / ".env")

# Active provider — change this one value to switch everything
# Options: "openai" | "gemini"
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "openai")

OPENAI_API_KEY  = os.getenv("OPENAI_API_KEY") or os.getenv("OPEN_AI_KEY", "")
GEMINI_API_KEY  = os.getenv("GEMINI_API_KEY", "")

WEATHER_API_KEY       = os.getenv("WEATHER_API_KEY", "")
OPEN_WEATHER_API_KEY  = os.getenv("OPEN_WEATHER_API_KEY", "")

# The engine that runs a chat turn: "fixed" (the fixed plan) or "loop" (the
# model calls the tools). docs/REBUILD_PLAN.md, phases 4b and 5.
CONCIERGE_ENGINE = os.getenv("CONCIERGE_ENGINE", "fixed")

# The country of a guest who saved no location. Emerson serves the UAE today.
# When it serves more countries, the guest's own location decides, and no
# prompt names a country (5 December 2026).
DEFAULT_COUNTRY = os.getenv("DEFAULT_COUNTRY", "UAE")

# Provider credentials are validated when a provider-backed operation runs.
# Keeping module import side-effect free lets health checks and routes that do not
# use an LLM (including the Phase 1 mock API) start independently.
