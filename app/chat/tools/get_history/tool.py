"""get_history: what the concierge remembers about the guest.

Step 1 of the chat (docs/REBUILD_PLAN.md, section 4.4). Code calls it before
the other steps, and the model never sees it. It only reads:

- the situation records of the guest, across chats, and the text that the model
  reads (section 5.7),
- the signals and the decision states of earlier turns in this chat, which the
  fixed plan uses.

The harness loads the chat messages and the curl profile (profile.py) before the
turn starts, so they are already in the TurnContext.
"""
import asyncio
from typing import List

from pydantic import BaseModel

from app.chat.models import EnvironmentalContext, SituationRecord, TurnContext
from app.chat.situation import read
from app.core.behaviour.limits import WEATHER_TIMEOUT_SECONDS
from app.core.environment import get_city_environmental_data, weather_bands


class Input(BaseModel):
    """get_history needs nothing more than the turn context."""


class Output(BaseModel):
    prior_signals: List[str]
    prior_decision_states: List[str]
    situation: List[SituationRecord]
    env: EnvironmentalContext
    # The situation as the model and the detector read it. It has no intent yet,
    # because the intent detector runs after this step.
    situation_text: str


async def _enrich_weather(env: EnvironmentalContext) -> EnvironmentalContext:
    """Fetch 24-hour weather bands when the guest's profile saved a city.

    A missing or slow weather response never fails the turn; existing bands on
    `env` win over fetched values.
    """
    if not env.city or (env.humidity_level is not None and env.heat_stress is not None):
        return env
    try:
        async with asyncio.timeout(WEATHER_TIMEOUT_SECONDS):
            data = await get_city_environmental_data(env.city, attribute="all")
    except Exception as exc:
        print(f"[GetHistory] Weather lookup skipped for {env.city!r}: {exc}")
        return env
    humidity_level, heat_stress = weather_bands(data)
    updates = {}
    if env.humidity_level is None and humidity_level is not None:
        updates["humidity_level"] = humidity_level
    if env.heat_stress is None and heat_stress is not None:
        updates["heat_stress"] = heat_stress
    return env.model_copy(update=updates) if updates else env


async def run(inp: Input, ctx: TurnContext) -> Output:
    # The Supabase client blocks, so each read runs in a thread. The reads and
    # any city weather lookup run at the same time.
    signals, states, records, env = await asyncio.gather(
        asyncio.to_thread(read.get_logged_signals, ctx.session_id),
        asyncio.to_thread(read.get_session_decision_states, ctx.session_id),
        asyncio.to_thread(read.get_active_records, ctx.user_id),
        _enrich_weather(ctx.env),
    )
    return Output(
        prior_signals=list(signals),
        prior_decision_states=sorted(states),
        situation=records,
        env=env,
        situation_text=read.describe_situation(records, ctx.profile, ctx.unknown_profile_fields, env),
    )
