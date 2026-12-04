"""build_strategy: Mrs Eve's rules. They give the decision state, the routine rules and the product filters.

Step 4 of the chat (docs/REBUILD_PLAN.md, section 4.4). The fixed plan gives it
the signals and the intent. In phase 4b the loop gives it the model's guess, and
the rules check that guess (section 6.3).
"""
from typing import List

from pydantic import BaseModel

from app.chat.models import SessionIntent, SessionSignal, StrategyPayload, TurnContext
from app.chat.tools.build_strategy.decision_engine import build_strategy_payload


class Input(BaseModel):
    signals: SessionSignal
    intent: SessionIntent
    # The states that the concierge already advised in this chat. The rules do
    # not repeat some of them, for example a reset.
    prior_decision_states: List[str] = []


class Output(BaseModel):
    strategy: StrategyPayload


async def run(inp: Input, ctx: TurnContext) -> Output:
    strategy = build_strategy_payload(
        ctx.profile, inp.signals, ctx.env, inp.intent, frozenset(inp.prior_decision_states),
    )
    return Output(strategy=strategy)
