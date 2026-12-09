"""build_strategy: Mrs Eve's rules. They give the decision state, the routine rules and the product filters.

Step 4 of the chat (docs/REBUILD_PLAN.md, section 4.4). It has two modes:

- The fixed plan gives no decision state. The engine picks one from the
  signals and the intent.
- The loop gives the decision state of the model's guess. Mrs Eve's guards
  check it (section 6.3). If they pass, the tool returns the routine rules for
  that state. If a guard blocks it, the tool returns the reason, and the loop
  tries the model's next guess (app/chat/turn/loop_calls.py).
"""
from typing import List, Optional

from pydantic import BaseModel, field_validator

from app.chat.knowledge.decision_states import DECISION_STATES
from app.chat.models import SessionIntent, SessionSignal, StrategyPayload, TurnContext
from app.chat.tools.build_strategy.decision_engine import build_strategy_payload, strategy_for_state
from app.chat.tools.build_strategy.guards import blocking_guard


class Input(BaseModel):
    signals: SessionSignal
    intent: SessionIntent
    # The states that the concierge already advised recently. The rules do
    # not repeat some of them, for example a reset.
    prior_decision_states: List[str] = []
    # The decision state of the model's guess (the loop). None: the engine picks (the fixed plan).
    decision_state: Optional[str] = None

    @field_validator("decision_state")
    @classmethod
    def _known_state(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and value not in DECISION_STATES:
            raise ValueError(f"{value!r} is not one of Mrs Eve's decision states: {', '.join(DECISION_STATES)}")
        return value


class Output(BaseModel):
    # None only when a guard blocked the model's guess.
    strategy: Optional[StrategyPayload] = None
    # The guard that blocked the model's guess, in plain words.
    blocked_by: Optional[str] = None


async def run(inp: Input, ctx: TurnContext) -> Output:
    delivered = frozenset(inp.prior_decision_states)
    if inp.decision_state is None:
        return Output(strategy=build_strategy_payload(ctx.profile, inp.signals, ctx.env, inp.intent, delivered))

    blocked = blocking_guard(inp.decision_state, inp.signals, ctx.profile, delivered)
    if blocked:
        return Output(blocked_by=blocked)
    return Output(strategy=strategy_for_state(inp.decision_state, ctx.profile, inp.signals, ctx.env, inp.intent))
