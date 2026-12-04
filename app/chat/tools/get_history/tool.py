"""get_history: what the concierge remembers from earlier turns of the chat.

Step 1 of the chat (docs/REBUILD_PLAN.md, section 4.4). Code calls it before
the other steps, and the model never sees it. It only reads.

The harness loads the chat messages and the curl profile (profile.py) before the
turn starts, so they are already in the TurnContext.
"""
import asyncio
from typing import List

from pydantic import BaseModel

from app.chat.models import TurnContext
from app.chat.situation import read


class Input(BaseModel):
    """get_history needs nothing more than the turn context."""


class Output(BaseModel):
    prior_signals: List[str]
    prior_decision_states: List[str]


async def run(inp: Input, ctx: TurnContext) -> Output:
    # The Supabase client blocks, so each read runs in a thread. The two reads
    # run at the same time.
    signals, states = await asyncio.gather(
        asyncio.to_thread(read.get_logged_signals, ctx.session_id),
        asyncio.to_thread(read.get_session_decision_states, ctx.session_id),
    )
    return Output(prior_signals=list(signals), prior_decision_states=sorted(states))
