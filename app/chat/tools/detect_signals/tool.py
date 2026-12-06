"""detect_signals: read the guest's words into signal labels, and read the intent of the turn.

Step 2 of the chat (docs/REBUILD_PLAN.md, section 4.4). Code calls it on every
turn (decision D1). The signal detector and the intent detector run at the same
time, and both read the last WINDOW messages. The harness merges the labels with
the labels of earlier turns, and saves each label with its quote (section 5.6).
"""
import asyncio
from typing import Dict

from pydantic import BaseModel

from app.chat.models import SessionIntent, SessionSignal, TurnContext
from app.chat.tools.detect_signals import intent_detector, signal_detector
from app.core.behaviour.limits import SIGNAL_WINDOW as WINDOW



class Input(BaseModel):
    # What the concierge already knows about the guest: the situation text from
    # get_history. With it, the detector sees the context of earlier chats and
    # can report a correction. The fixed plan leaves it empty.
    known: str = ""


class Output(BaseModel):
    # The labels of this turn only, before the harness merges them with the
    # labels of earlier turns.
    signals: SessionSignal
    # For each label that is on: the guest's words that show it.
    quotes: Dict[str, str] = {}
    # For each known label that the guest says is no longer true: the guest's words.
    corrections: Dict[str, str] = {}
    intent: SessionIntent


async def run(inp: Input, ctx: TurnContext) -> Output:
    detected, intent = await asyncio.gather(
        signal_detector.detect_signals(ctx.messages[-WINDOW:], known=inp.known),
        intent_detector.process_session_intent(ctx.messages, window_size=WINDOW),
    )
    return Output(
        signals=detected,
        quotes=detected.get("quotes", {}),
        corrections=detected.get("corrections", {}),
        intent=intent,
    )
