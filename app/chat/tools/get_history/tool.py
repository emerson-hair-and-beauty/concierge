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

from app.chat.models import SituationRecord, TurnContext
from app.chat.situation import read


class Input(BaseModel):
    """get_history needs nothing more than the turn context."""


class Output(BaseModel):
    prior_signals: List[str]
    prior_decision_states: List[str]
    situation: List[SituationRecord]
    # The situation as the model and the detector read it. It has no intent yet,
    # because the intent detector runs after this step.
    situation_text: str


async def run(inp: Input, ctx: TurnContext) -> Output:
    # The Supabase client blocks, so each read runs in a thread. The reads run
    # at the same time.
    signals, states, records = await asyncio.gather(
        asyncio.to_thread(read.get_logged_signals, ctx.session_id),
        asyncio.to_thread(read.get_session_decision_states, ctx.session_id),
        asyncio.to_thread(read.get_active_records, ctx.user_id),
    )
    return Output(
        prior_signals=list(signals),
        prior_decision_states=sorted(states),
        situation=records,
        situation_text=read.describe_situation(records, ctx.profile, ctx.unknown_profile_fields, ctx.env),
    )
