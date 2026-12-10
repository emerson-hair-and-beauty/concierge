"""compose_response: write the reply in Emerson's voice and stream it, or ask the guest one question.

Step 7 of the chat (docs/REBUILD_PLAN.md, section 4.4). It ends the turn. It has
two modes:

- advise: the writer model writes the reply from the strategy, the delivery
  plan and the products. In the loop it also gets the model's handover
  (section 6.5). The reply streams, so run() yields one Output for each piece:
  the text in parts, then the token use.
- ask: code, no model. It sends the lead-in and one question as one message,
  with 2 to 4 tap options when the answer is one of a few choices, or none for
  an open question. The loop checks the question limit before it calls this
  mode (section 6.4).
"""
from typing import AsyncGenerator, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from app.chat.models import (
    ClarificationOption,
    ClarificationRequest,
    JTEDeliveryPlan,
    Product,
    ProductStep,
    ResponseComposerInput,
    StrategyPayload,
    TurnContext,
)
from app.chat.tools.compose_response import response_composer
from app.core.behaviour.limits import WRITER_RECENT_MESSAGES as RECENT_MESSAGES



class Handover(BaseModel):
    """What the loop model tells the writer (docs/REBUILD_PLAN.md, section 6.5).

    The strategy and the delivery plan come from code, not from this handover.
    """
    situation: str = Field(description="Your current view of the guest's situation, in 2 or 3 sentences.")
    facts: List[str] = Field(default=[], description="The facts about the guest that matter, each with their words.")
    acting_on: str = Field(description="The guess that the advice acts on.")
    open_guesses: List[str] = Field(default=[], description="The guesses that stay open.")
    limits: List[str] = Field(default=[], description="What is still not known. The reply says it.")
    must_tell: List[str] = Field(default=[], description="What the reply must tell the guest, with the routine steps.")
    references: List[str] = Field(
        default=[], description="The Emerson blog findings that the advice uses: the point, and the link.",
    )

    def as_text(self) -> str:
        def lines(items: List[str]) -> str:
            return "\n".join(f"- {item}" for item in items) if items else "- none"

        return (
            f"Situation: {self.situation}\n"
            f"Facts:\n{lines(self.facts)}\n"
            f"The advice acts on: {self.acting_on}\n"
            f"Guesses that stay open:\n{lines(self.open_guesses)}\n"
            f"Not known (say so in the reply):\n{lines(self.limits)}\n"
            f"The reply must tell the guest:\n{lines(self.must_tell)}\n"
            f"From the Emerson blog:\n{lines(self.references)}"
        )


class Input(BaseModel):
    mode: Literal["advise", "ask"] = "advise"
    # advise
    strategy: Optional[StrategyPayload] = None
    delivery_plan: Optional[JTEDeliveryPlan] = None
    products: List[Product] = []
    # The loop: the products grouped by routine step, in place of `products` (decision D3).
    products_by_step: List[ProductStep] = []
    # The loop: Mrs Eve's routine step titles, in order, for a reply that names no product.
    routine_steps: List[str] = []
    handover: Optional[Handover] = None
    # ask
    lead_in: Optional[str] = None             # what the concierge says before the question
    question: Optional[str] = None
    options: List[str] = Field(default=[], max_length=4)

    @model_validator(mode="after")
    def _mode_has_its_fields(self) -> "Input":
        if self.mode == "advise" and not (self.strategy and self.delivery_plan):
            raise ValueError("advise needs the strategy and the delivery plan")
        if self.mode == "ask" and not (self.question and len(self.options) != 1):
            raise ValueError("ask needs one question, and no tap options or 2 to 4 of them")
        return self


class Output(BaseModel):
    """One piece of the turn's end. The caller sends each piece as one stream event."""
    type: str                                 # "content", "token_usage", "thought" (Gemini only), or "clarification"
    content: Optional[str] = None             # the text, for "content" and "thought"
    model: Optional[str] = None               # the writer model, for "token_usage"
    usage: Optional[Dict[str, int]] = None    # the token counts, for "token_usage"
    clarification: Optional[ClarificationRequest] = None   # the question, for "clarification"

    def as_event(self) -> Dict:
        """The stream event: only the fields that the piece has."""
        if self.clarification:
            return {"type": "clarification", "content": self.clarification.model_dump()}
        return self.model_dump(exclude_unset=True)


def _message_with_question(inp: Input) -> str:
    """The lead-in, then the question, as one message to the guest."""
    return " ".join(part.strip() for part in (inp.lead_in, inp.question) if part and part.strip())


async def run(inp: Input, ctx: TurnContext) -> AsyncGenerator[Output, None]:
    if inp.mode == "ask":
        yield Output(type="clarification", clarification=ClarificationRequest(
            question=_message_with_question(inp), options=[ClarificationOption(label=o) for o in inp.options],
        ))
        return

    composer_input = ResponseComposerInput(
        strategy_payload=inp.strategy,
        jte_delivery_plan=inp.delivery_plan,
        profile_state=ctx.profile,
        env=ctx.env,
        candidate_products=[p.as_dict() for p in inp.products],
        products_by_step=inp.products_by_step,
        routine_steps=inp.routine_steps,
        recent_messages=ctx.messages[-RECENT_MESSAGES:],
        conversation_summary=ctx.conversation_summary,
        handover=inp.handover.as_text() if inp.handover else None,
    )
    async for chunk in response_composer.compose_response(composer_input):
        yield Output.model_validate(chunk)
