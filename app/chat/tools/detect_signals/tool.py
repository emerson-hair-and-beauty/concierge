"""detect_signals: read the guest's words into signal labels, and read the intent of the turn.

Step 2 of the chat (docs/REBUILD_PLAN.md, section 4.4). Code calls it on every
turn (decision D1). The signal detector and the intent detector run at the same
time, and both read the last WINDOW messages. The harness merges the labels with
the labels of earlier turns.
"""
import asyncio

from pydantic import BaseModel

from app.chat.models import SessionIntent, SessionSignal, TurnContext
from app.chat.tools.detect_signals import intent_detector, signal_detector

WINDOW = 10


class Input(BaseModel):
    """detect_signals reads the messages of the turn context."""


class Output(BaseModel):
    # The labels of this turn only, before the harness merges them with the
    # labels of earlier turns.
    signals: SessionSignal
    intent: SessionIntent


async def run(inp: Input, ctx: TurnContext) -> Output:
    signals, intent = await asyncio.gather(
        signal_detector.detect_signals(ctx.messages[-WINDOW:]),
        intent_detector.process_session_intent(ctx.messages, window_size=WINDOW),
    )
    return Output(signals=signals, intent=intent)
