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

# The settings that change how the AI behaves (the engine, the default country,
# the models, the limits) are in app/core/behaviour/. This file keeps the keys
# and the provider.

# Provider credentials are validated when a provider-backed operation runs.
# Keeping module import side-effect free lets health checks and routes that do not
# use an LLM (including the Phase 1 mock API) start independently.
