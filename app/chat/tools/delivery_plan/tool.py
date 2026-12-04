"""delivery_plan: the JTE. It decides how the reply is delivered.

Step 5 of the chat (docs/REBUILD_PLAN.md, section 4.4). Code calls it right
after build_strategy. It returns the mode, the depth, the call to action, the
product exposure, the tone, and the question strategy.
"""
from pydantic import BaseModel

from app.chat.models import JTEDeliveryPlan, StrategyPayload, TurnContext
from app.chat.tools.delivery_plan.jte import resolve_delivery_plan


class Input(BaseModel):
    strategy: StrategyPayload


class Output(BaseModel):
    plan: JTEDeliveryPlan


async def run(inp: Input, ctx: TurnContext) -> Output:
    return Output(plan=resolve_delivery_plan(inp.strategy.jte_input, inp.strategy.decision_state))
