"""compose_response: write the reply in Emerson's voice, and stream it.

Step 7 of the chat (docs/REBUILD_PLAN.md, section 4.4). It ends the turn. The
reply streams, so run() yields one Output for each piece of the reply: the text
in parts, then the token use.
"""
from typing import AsyncGenerator, Dict, List, Optional

from pydantic import BaseModel

from app.chat.models import JTEDeliveryPlan, Product, ResponseComposerInput, StrategyPayload, TurnContext
from app.chat.tools.compose_response import response_composer

# The writer reads the guest's own words from the last few messages.
RECENT_MESSAGES = 6


class Input(BaseModel):
    strategy: StrategyPayload
    delivery_plan: JTEDeliveryPlan
    products: List[Product] = []


class Output(BaseModel):
    """One piece of the reply. The fixed plan sends each piece as one stream event."""
    type: str                                 # "content", "token_usage", or "thought" (Gemini only)
    content: Optional[str] = None             # the text, for "content" and "thought"
    model: Optional[str] = None               # the writer model, for "token_usage"
    usage: Optional[Dict[str, int]] = None    # the token counts, for "token_usage"

    def as_event(self) -> Dict:
        """The stream event: only the fields that the piece has."""
        return self.model_dump(exclude_unset=True)


async def run(inp: Input, ctx: TurnContext) -> AsyncGenerator[Output, None]:
    composer_input = ResponseComposerInput(
        strategy_payload=inp.strategy,
        jte_delivery_plan=inp.delivery_plan,
        profile_state=ctx.profile,
        env=ctx.env,
        candidate_products=[p.as_dict() for p in inp.products],
        recent_messages=ctx.messages[-RECENT_MESSAGES:],
        conversation_summary=ctx.conversation_summary,
    )
    async for chunk in response_composer.compose_response(composer_input):
        yield Output.model_validate(chunk)
